"""Entry point: ``python -m jarvis`` or the ``jarvis-backend`` script."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
import threading
import time

import psutil
import uvicorn
from dotenv import load_dotenv

from jarvis.api.app import build_services, create_app
from jarvis.config import ENV_FILES, Settings


def configure_logging(settings: Settings) -> None:
    settings.ensure_data_dir()
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            settings.data_dir / "jarvis.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
    ]
    if sys.stderr is not None:  # absent in a windowed (no-console) build
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
    )


def watch_parent(pid: int) -> None:
    """Exit when the desktop shell that launched this process disappears.

    The shell stops the backend on a normal quit; this covers crashes and
    forced termination so no command-capable server is left running unattended.
    """

    def loop() -> None:
        while psutil.pid_exists(pid):
            time.sleep(2)
        logging.getLogger("jarvis").info("Parent process %s exited; shutting down.", pid)
        os._exit(0)

    threading.Thread(target=loop, name="parent-watch", daemon=True).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis assistant backend")
    parser.add_argument("--host", help="Interface to bind (default 127.0.0.1)")
    parser.add_argument("--port", type=int, help="Port to bind (default 8765)")
    args = parser.parse_args()

    for env_file in ENV_FILES:  # lets a local .env supply provider keys during development
        load_dotenv(env_file)
    settings = Settings()
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    configure_logging(settings)
    log = logging.getLogger("jarvis")
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        log.warning(
            "Binding to %s exposes an API that can run commands. Loopback is strongly advised.",
            settings.host,
        )

    parent = os.environ.get("JARVIS_PARENT_PID", "")
    if parent.isdigit():
        watch_parent(int(parent))

    services = build_services(settings)
    log.info(
        "Jarvis %s listening on http://%s:%s (provider: %s, data: %s)",
        services.settings.assistant_name,
        settings.host,
        settings.port,
        services.router.active(),
        settings.data_dir,
    )
    uvicorn.run(
        create_app(services),
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
