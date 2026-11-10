from __future__ import annotations

import json
import sys

import pytest

from jarvis.memory.store import Store
from jarvis.tools import shell, web
from jarvis.tools.apps import launch, resolve_alias
from jarvis.tools.registry import Risk, Tool, ToolContext, ToolRegistry


async def _noop(event) -> None:
    return None


@pytest.fixture
def ctx(services) -> ToolContext:
    return ToolContext(services.settings, services.store, _noop, None)


async def invoke(services, ctx, name: str, **arguments):
    tool = services.registry.get(name)
    assert tool.validate(arguments) is None
    return await tool.handler(arguments, ctx)


# --- registry -------------------------------------------------------------------
def test_registry_validates_and_rejects_duplicates() -> None:
    registry = ToolRegistry()

    @registry.tool(
        name="echo",
        description="Echo",
        risk=Risk.SAFE,
        parameters={"properties": {"text": {"type": "string"}}, "required": ["text"]},
    )
    async def echo(args, ctx):
        return args["text"]

    tool = registry.get("echo")
    assert tool.validate({"text": "hi"}) is None
    assert "required" in tool.validate({})
    assert "Additional properties" in tool.validate({"text": "hi", "extra": 1})
    assert tool.validate("nope") == "Arguments must be a JSON object."
    assert registry.specs()[0]["name"] == "echo"
    with pytest.raises(ValueError):
        registry.register(Tool(name="echo", description="", parameters={}, handler=echo))


def test_every_builtin_tool_is_well_formed(services) -> None:
    tools = services.registry.all()
    assert {t.name for t in tools} >= {
        "system_stats",
        "list_processes",
        "find_largest_files",
        "list_directory",
        "read_text_file",
        "open_application",
        "open_url",
        "run_command",
        "web_search",
        "fetch_url",
        "remember",
        "recall",
        "forget",
        "set_plan",
    }
    for tool in tools:
        assert tool.description and tool.parameters["type"] == "object"
    # Anything that executes or reaches the network is never "safe".
    for name in ("run_command", "open_application", "fetch_url", "web_search", "remember"):
        assert services.registry.get(name).risk >= Risk.MODERATE


# --- system and files -------------------------------------------------------------
async def test_system_tools_return_real_readings(services, ctx) -> None:
    stats = json.loads(await invoke(services, ctx, "system_stats"))
    assert stats["memory"]["total_gb"] > 0 and stats["disk"]["total_gb"] > 0
    processes = json.loads(await invoke(services, ctx, "list_processes", sort_by="memory", limit=3))
    assert len(processes) == 3
    assert processes[0]["memory_mb"] >= processes[-1]["memory_mb"]


async def test_find_largest_files(services, ctx, tmp_path) -> None:
    tmp_path = tmp_path / "scan"
    (tmp_path / "sub").mkdir(parents=True)
    (tmp_path / "small.txt").write_bytes(b"x" * 10)
    (tmp_path / "sub" / "big.bin").write_bytes(b"x" * 5000)
    (tmp_path / "medium.log").write_bytes(b"x" * 900)
    result = await invoke(services, ctx, "find_largest_files", path=str(tmp_path), limit=2)
    data = json.loads(result.content)
    assert [f["path"].replace("\\", "/").rsplit("/", 1)[-1] for f in data["largest"]] == [
        "big.bin",
        "medium.log",
    ]
    assert data["complete"] and data["largest"][0]["size"] == "4.9 KB"


async def test_file_tools_enforce_the_path_policy(services, ctx, tmp_path) -> None:
    outside = "/etc" if sys.platform != "win32" else "C:\\Windows"
    assert (await invoke(services, ctx, "list_directory", path=outside)).is_error
    secret = tmp_path / ".env"
    secret.write_text("API_KEY=abc")
    result = await invoke(services, ctx, "read_text_file", path=str(secret))
    assert result.is_error and "abc" not in result.content


async def test_read_text_file_tail_and_untrusted_flag(services, ctx, tmp_path) -> None:
    log = tmp_path / "app.log"
    log.write_text("\n".join(f"line {i}" for i in range(2000)))
    result = await invoke(services, ctx, "read_text_file", path=str(log), tail=True, max_bytes=300)
    assert result.untrusted and "line 1999" in result.content and "line 0\n" not in result.content
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\x00\x01\x02" * 100)
    assert (await invoke(services, ctx, "read_text_file", path=str(binary))).is_error


async def test_list_directory_newest_first(services, ctx, tmp_path) -> None:
    import os

    for index, name in enumerate(["old.log", "new.log"]):
        path = tmp_path / name
        path.write_text("x")
        os.utime(path, (1_700_000_000 + index * 100, 1_700_000_000 + index * 100))
    data = json.loads((await invoke(services, ctx, "list_directory", path=str(tmp_path))).content)
    names = [e["name"] for e in data["entries"] if e["name"].endswith(".log")]
    assert names == ["new.log", "old.log"]


# --- shell ------------------------------------------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="bash")
async def test_run_command_captures_output_and_exit_code(services, ctx) -> None:
    ok = await invoke(
        services, ctx, "run_command", command="echo hello && echo oops 1>&2", shell="bash"
    )
    assert not ok.is_error and "hello" in ok.content and "oops" in ok.content
    failed = await invoke(services, ctx, "run_command", command="exit 3", shell="bash")
    assert failed.is_error and "exit code: 3" in failed.content
    slow = await invoke(
        services, ctx, "run_command", command="sleep 5", shell="bash", timeout_seconds=1
    )
    assert slow.is_error and "timed out" in slow.content


@pytest.mark.skipif(sys.platform == "win32", reason="bash")
async def test_child_processes_do_not_inherit_secrets(services, ctx, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak")
    monkeypatch.setenv("JARVIS_API_TOKEN", "tok-leak")
    result = await invoke(services, ctx, "run_command", command="env", shell="bash")
    assert "sk-leak" not in result.content and "tok-leak" not in result.content


def test_shell_argv() -> None:
    assert shell.build_argv("ls", "wsl") == ["wsl.exe", "--", "bash", "-lc", "ls"]
    assert shell.build_argv("dir", "cmd") == ["cmd.exe", "/d", "/s", "/c", "dir"]
    assert shell.build_argv("Get-Date", "powershell")[-2:] == ["-Command", "Get-Date"]
    with pytest.raises(ValueError):
        shell.build_argv("x", "fish")


# --- applications -------------------------------------------------------------------
def test_launch_rejects_shell_metacharacters() -> None:
    for name, arguments in (
        ("notepad & calc", []),
        ("code", ["proj & del x"]),
        ("code", ['a"b']),
        ("x|y", []),
    ):
        with pytest.raises(ValueError):
            launch(name, arguments)


@pytest.mark.parametrize(
    ("name", "arguments", "risk", "blocked"),
    [
        ("VS Code", ["D:/dev/app"], Risk.MODERATE, False),
        ("notepad", [], Risk.MODERATE, False),
        ("powershell", [], Risk.MODERATE, False),  # just opens a terminal
        # An interpreter with arguments is command execution in disguise.
        ("powershell", ["-Command", "Get-Date"], Risk.HIGH, False),
        ("cmd", ["/c", "whoami"], Risk.HIGH, False),
        ("python", ["-c", "print(1)"], Risk.HIGH, False),
        ("wsl", ["ls"], Risk.HIGH, False),
        ("C:/Windows/System32/cmd.exe", ["/c", "dir"], Risk.HIGH, False),
        ("bash", ["-c", "rm -rf /"], Risk.HIGH, True),
        # Arbitrary executables and scripts by path.
        ("C:/Users/me/Downloads/setup.exe", [], Risk.HIGH, False),
        ("installer.msi", [], Risk.HIGH, False),
        ("./run.sh", [], Risk.HIGH, False),
    ],
)
def test_launching_interpreters_or_binaries_is_high_risk(name, arguments, risk, blocked) -> None:
    from jarvis.tools.apps import assess_launch

    assessment = assess_launch({"name": name, "arguments": arguments})
    assert assessment.risk is risk and assessment.blocked is blocked


def test_open_application_uses_the_launch_assessment(services) -> None:
    tool = services.registry.get("open_application")
    call = {"name": "powershell", "arguments": ["-Command", "Remove-Item x"]}
    assessment = tool.assessment(call)
    assert assessment.risk is Risk.HIGH and assessment.destructive


def test_aliases_resolve_per_platform() -> None:
    assert resolve_alias("VS Code") in ("code", "Visual Studio Code")
    assert resolve_alias("some-unknown-app") == "some-unknown-app"


async def test_open_url_only_accepts_web_urls(services, ctx) -> None:
    for url in ("file:///etc/passwd", "javascript:alert(1)", "ms-settings:", "notaurl"):
        assert (await invoke(services, ctx, "open_url", url=url)).is_error


# --- web --------------------------------------------------------------------------
def test_html_to_text_strips_markup_and_scripts() -> None:
    title, text = web.html_to_text(
        "<html><head><title>News</title><style>p{}</style></head><body>"
        "<script>steal()</script><h1>Headline</h1><p>First &amp; second.</p></body></html>"
    )
    assert title == "News"
    assert text == "Headline\nFirst & second."


def test_search_result_parsing() -> None:
    html = """
    <div class="result"><a class="result__a"
      href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fai&rut=x">AI <b>News</b></a>
      <a class="result__snippet" href="#">Latest   developments.</a></div>
    <div class="result"><a class="result__a" href="https://second.example/">Second</a>
      <div class="result__snippet">More.</div></div>
    """
    assert web.parse_search_results(html, 5) == [
        {"title": "AI News", "url": "https://example.com/ai", "snippet": "Latest developments."},
        {"title": "Second", "url": "https://second.example/", "snippet": "More."},
    ]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/api/status",
        "http://localhost/",
        "http://169.254.169.254/latest",
        "http://192.168.1.1/",
        "http://[::1]/",
        "ftp://example.com/x",
        "file:///etc/passwd",
    ],
)
async def test_fetch_refuses_local_and_private_addresses(url: str) -> None:
    assert await web.check_url(url) is not None


async def test_fetch_url_tool_reports_refusal(services, ctx) -> None:
    result = await invoke(services, ctx, "fetch_url", url="http://127.0.0.1:8765/api/status")
    assert result.is_error and "not on the public internet" in result.content


# --- memory -------------------------------------------------------------------------
async def test_memory_tools(services, ctx) -> None:
    saved = await invoke(
        services, ctx, "remember", content="Dev server starts with npm run dev", category="project"
    )
    assert "memory #1" in saved.content
    found = json.loads(
        (await invoke(services, ctx, "recall", query="how do I start the dev server")).content
    )
    assert found[0]["category"] == "project"
    assert (await invoke(services, ctx, "forget", memory_id=1)).content == "Forgotten."
    assert (await invoke(services, ctx, "forget", memory_id=1)).is_error


def test_store_search_and_conversations(tmp_path) -> None:
    store = Store(tmp_path / "t.db")
    store.add_memory("Favourite editor is VS Code", "application")
    store.add_memory("Lives in Pune", "fact")
    assert [m["content"] for m in store.search_memories("which editor do I use?")] == [
        "Favourite editor is VS Code"
    ]
    assert store.search_memories("the of and") == []
    assert store.search_memories('"; DROP TABLE memories; --') == []
    with pytest.raises(ValueError):
        store.add_memory("x", "bogus")
    cid = store.create_conversation()
    for i in range(5):
        store.add_message(cid, "user" if i % 2 == 0 else "assistant", f"m{i}")
    assert [m["content"] for m in store.get_messages(cid, limit=2)] == ["m3", "m4"]
    assert store.list_conversations()[0]["title"] == "m0"
    assert store.delete_conversation(cid) and store.get_messages(cid) == []
    store.set_setting("k", {"a": 1})
    assert store.get_setting("k") == {"a": 1} and store.get_setting("missing", 7) == 7
    store.close()
