"""Bounded diagnostics for Python failures and native-client disconnects."""

import asyncio
import faulthandler
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

log_dir = Path(
    os.environ.get("FLET_APP_STORAGE_DATA") or Path(__file__).resolve().parent.parent
)
log_dir.mkdir(parents=True, exist_ok=True)
log_path = log_dir / "player.log"
handler = RotatingFileHandler(
    log_path, maxBytes=4 * 1024 * 1024, backupCount=3, encoding="utf-8"
)
handler.setFormatter(
    logging.Formatter(
        "%(asctime)s | %(levelname)s | pid=%(process)d | %(filename)s | %(funcName)s | %(message)s"
    )
)
root = logging.getLogger()
root.setLevel(logging.INFO)
root.addHandler(handler)

# This covers the Python process. Flutter runs separately: its .ips crash report
# is the source of truth for a native client crash, not a Python try/except block.
_fault_file = (log_dir / "python-fault.log").open("a", encoding="utf-8")
faulthandler.enable(file=_fault_file, all_threads=True)


def uncaught(exc_type, exc, traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, traceback)
    else:
        logging.critical(
            "Unhandled Python exception", exc_info=(exc_type, exc, traceback)
        )


def thread_error(args):
    logging.critical(
        "Unhandled thread exception",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


sys.excepthook = uncaught
threading.excepthook = thread_error


def install_asyncio_logging():
    loop = asyncio.get_running_loop()
    if getattr(loop, "_simplay_error_logging", False):
        return
    previous = loop.get_exception_handler()

    def report(current_loop, context):
        error = context.get("exception")
        logging.error(
            "Async task failed: %s",
            context.get("message"),
            exc_info=(type(error), error, error.__traceback__) if error else None,
        )
        if previous:
            previous(current_loop, context)
        else:
            current_loop.default_exception_handler(context)

    loop.set_exception_handler(report)
    loop._simplay_error_logging = True
