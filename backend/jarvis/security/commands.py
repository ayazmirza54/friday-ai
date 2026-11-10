"""Static validation of shell commands before anything is executed.

A model-generated command is never trusted. Each one is classified as:

* **blocked**     - catastrophic or download-and-execute patterns; never run.
* **destructive** - deletes, kills, reconfigures or publishes; always asks,
                    even if the user set the shell tool to "allow".
* **read-only**   - a small allowlist of inspection commands with no shell
                    metacharacters; may run without a prompt.
* anything else   - high risk; asks by default.

The allowlist is intentionally conservative: when in doubt, the user decides.
"""

from __future__ import annotations

import re
import shlex

from jarvis.tools.registry import Assessment, Risk

_I = re.IGNORECASE

_BLOCKED: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r":\(\)\s*\{.*\|.*&\s*\}\s*;"), "fork bomb"),
    (
        re.compile(r"\brm\s+(-\w+\s+)*(--no-preserve-root\s+)?(/|/\*|~|~/\*|\$HOME)(\s|$)", _I),
        "recursive delete of a root or home directory",
    ),
    (re.compile(r"\bmkfs(\.\w+)?\b", _I), "filesystem format"),
    (re.compile(r"\bdd\b.*\bof=/dev/(sd|nvme|hd|disk)", _I), "raw disk overwrite"),
    (re.compile(r"\bformat(\.com)?\s+[a-z]:", _I), "drive format"),
    (re.compile(r"\b(format-volume|clear-disk|initialize-disk)\b", _I), "disk wipe"),
    (re.compile(r"\bdiskpart\b", _I), "disk partitioning"),
    (re.compile(r"\bcipher\s+/w", _I), "free-space wipe"),
    (re.compile(r"\bbcdedit\b", _I), "boot configuration change"),
    (
        re.compile(
            r"\b(remove-item|rm|del|rd|rmdir)\b[^|;&]*\s[\"']?[a-z]:[\\/]?\*?[\"']?(\s|$)", _I
        ),
        "delete of an entire drive",
    ),
    (
        re.compile(
            r"\b(remove-item|rm|del|rd|rmdir)\b.*([a-z]:[\\/]windows\b|\bsystem32\b|windir)", _I
        ),
        "delete inside the Windows directory",
    ),
    (re.compile(r"\breg(\.exe)?\s+delete\s+[\"']?hk(lm|ey_local_machine)", _I), "registry delete"),
    (
        re.compile(r"\bset-mppreference\b.*-disable|\bdisablerealtimemonitoring\b", _I),
        "disabling antivirus protection",
    ),
    (re.compile(r"\bvssadmin\b.*\bdelete\b", _I), "shadow copy deletion"),
    (
        re.compile(
            r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^|]*\|\s*"
            r"(sudo\s+)?(sh|bash|zsh|iex|invoke-expression|python\d?|powershell|pwsh)\b",
            _I,
        ),
        "download-and-execute",
    ),
    (
        re.compile(
            r"\b(iex|invoke-expression)\b.*\b(iwr|irm|downloadstring|invoke-webrequest)\b", _I
        ),
        "download-and-execute",
    ),
    (re.compile(r"-e(nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{40,}", _I), "encoded PowerShell payload"),
]

_DESTRUCTIVE: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\b(rm|del|erase|rd|rmdir|unlink|shred|remove-item|ri|clear-content)\b", _I),
        "deletes files",
    ),
    (re.compile(r"\b(mv|move|move-item|ren|rename|rename-item)\b", _I), "moves or renames files"),
    (re.compile(r"(^|[^2>&])>{1,2}(?!&)"), "writes or overwrites a file"),
    (
        re.compile(r"\b(set-content|out-file|add-content|tee|tee-object|new-item|copy-item)\b", _I),
        "writes files",
    ),
    (
        re.compile(
            r"\b(shutdown|restart-computer|stop-computer|reboot|halt|poweroff|logoff)\b", _I
        ),
        "shuts down or restarts the machine",
    ),
    (
        re.compile(r"\b(taskkill|stop-process|kill|pkill|killall|stop-service|spps)\b", _I),
        "terminates processes or services",
    ),
    (
        re.compile(
            r"\bgit\s+(push|reset|clean|rebase|checkout\s+--|branch\s+-d|commit|merge)\b", _I
        ),
        "changes or publishes git state",
    ),
    (re.compile(r"\b(sudo|su|runas|doas)\b|-verb\s+runas", _I), "requests elevated privileges"),
    (
        re.compile(
            r"\b(reg(\.exe)?\s+(add|delete|import)|set-itemproperty|new-itemproperty)\b", _I
        ),
        "edits the registry",
    ),
    (
        re.compile(
            r"\b(sc(\.exe)?\s+(config|delete|create|stop)|net\s+(user|localgroup|stop))\b", _I
        ),
        "changes services or accounts",
    ),
    (
        re.compile(
            r"\b(set-executionpolicy|netsh|schtasks|crontab|chmod|chown|icacls|takeown)\b", _I
        ),
        "changes system configuration or permissions",
    ),
    (
        re.compile(
            r"\b(pip|pip3|npm|pnpm|yarn|winget|choco|scoop|apt|apt-get|brew|cargo)\s+"
            r"(install|uninstall|remove|add|upgrade|update|i)\b",
            _I,
        ),
        "installs or removes software",
    ),
    (
        re.compile(
            r"\b(send-mailmessage|mail|sendmail|curl\b.*\s-(d|F|X)\b|invoke-webrequest\b.*"
            r"-method\s+(post|put|delete))",
            _I,
        ),
        "sends data to another system",
    ),
    (
        re.compile(r"\b(iex|invoke-expression|eval|start-process)\b", _I),
        "executes dynamically built code",
    ),
]

# First word of a command that only inspects local state. Two groups are
# excluded on purpose: file-content readers (reads go through the file tools,
# which enforce the sensitive-path policy) and anything that talks to the
# network such as ping or nslookup (a lookup can carry data out).
_READ_ONLY = frozenset(
    """
    dir ls pwd cd whoami hostname ver date time uptime uname df du free ps top
    tasklist systeminfo ipconfig ifconfig where which echo tree nproc lscpu arch id
    get-childitem gci get-location gl get-date get-process gps get-service gsv
    get-computerinfo get-volume get-psdrive get-netadapter get-netipaddress
    get-command get-host get-uptime get-culture get-timezone test-path resolve-path
    """.split()
)
_READ_ONLY_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "git": frozenset("status log diff branch remote show rev-parse describe tag".split()),
    "docker": frozenset("ps images version info".split()),
    "wsl": frozenset("--list -l --status --version".split()),
    "npm": frozenset("ls list --version -v".split()),
    "pip": frozenset("list show --version freeze".split()),
}
_VERSION_FLAGS = frozenset("--version -v -V version".split())
_VERSION_TOOLS = frozenset(
    "python python3 py node npm pnpm yarn cargo rustc go java dotnet code git docker".split()
)
# Pipeline stages that only reshape text they receive on stdin.
_PS_FILTERS = frozenset(
    """
    sort-object select-object measure-object format-table format-list out-string
    ft fl sort select measure group-object
    """.split()
)
_UNIX_FILTERS = frozenset("sort head tail wc uniq nl".split())
# Any of these means the command can do more than its first word suggests.
_METACHARACTERS = re.compile(r"[;&<>`$(){}\n\r]|\|\|")


def _split(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=False)
    except ValueError:
        return []


def _segment_is_read_only(tokens: list[str], *, first: bool) -> bool:
    if not tokens:
        return False
    head = tokens[0].lower().removesuffix(".exe")
    args = tokens[1:]
    if not first:
        if head in _PS_FILTERS:
            return True
        # Unix filters may only take flags or numbers, never a file operand.
        return head in _UNIX_FILTERS and all(
            a.startswith("-") or a.lstrip("+").isdigit() for a in args
        )
    if head in _READ_ONLY:
        return True
    if head in _READ_ONLY_SUBCOMMANDS and args:
        return args[0].lower() in _READ_ONLY_SUBCOMMANDS[head]
    return head in _VERSION_TOOLS and len(args) == 1 and args[0] in _VERSION_FLAGS


def is_read_only(command: str) -> bool:
    if _METACHARACTERS.search(command):
        return False
    segments = command.split("|")
    return all(
        _segment_is_read_only(_split(seg.strip()), first=(i == 0)) for i, seg in enumerate(segments)
    )


def assess_command(command: str) -> Assessment:
    """Classify ``command``. Pure function: nothing is executed."""
    text = command.strip()
    if not text:
        return Assessment(Risk.HIGH, "Empty command", blocked=True)
    if len(text) > 4000:
        return Assessment(Risk.HIGH, "Command is too long to review safely", blocked=True)
    if "\x00" in text:
        return Assessment(Risk.HIGH, "Command contains a NUL byte", blocked=True)

    for pattern, why in _BLOCKED:
        if pattern.search(text):
            return Assessment(Risk.HIGH, f"Blocked: {why}", blocked=True, destructive=True)
    for pattern, why in _DESTRUCTIVE:
        if pattern.search(text):
            return Assessment(Risk.HIGH, f"This command {why}", destructive=True)
    if is_read_only(text):
        return Assessment(Risk.SAFE, "Read-only inspection command")
    return Assessment(Risk.HIGH, "Runs an arbitrary shell command")
