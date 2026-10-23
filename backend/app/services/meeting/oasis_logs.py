"""Import OASIS with its log files written to logs/oasis instead of a log folder in the working directory."""

import logging
import os
import shutil
import tempfile
from typing import Callable

from app.utils.logger import LOG_DIR

OASIS_LOG_DIR = os.path.join(LOG_DIR, "oasis")

# Loggers that OASIS gives a file handler under ./log when it is first imported.
_OASIS_LOGGERS = ("oasis.env", "social.twitter", "social.agent", "table")


def _redirect_file_handlers(path_for: Callable[[str, str], str], mode: str) -> None:
    """Swap each OASIS file handler for one writing to path_for(logger name, current file path)."""
    for name in _OASIS_LOGGERS:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            if not isinstance(handler, logging.FileHandler):
                continue
            # Appending handlers open lazily so loggers that never write leave no empty file.
            replacement = logging.FileHandler(
                path_for(name, handler.baseFilename), mode=mode, encoding="utf-8", delay=mode == "a",
            )
            replacement.setLevel(handler.level)
            replacement.setFormatter(handler.formatter)
            logger.removeHandler(handler)
            handler.close()
            logger.addHandler(replacement)


def use_simulation_log_dir(log_dir: str) -> None:
    """Write OASIS logs of this run to log_dir, one file per logger, overwritten on each run."""
    os.makedirs(log_dir, exist_ok=True)
    _redirect_file_handlers(lambda name, _: os.path.join(log_dir, f"{name}.log"), mode="w")


def _import_oasis() -> None:
    """Import OASIS from a scratch directory, then point its file handlers at logs/oasis."""
    os.makedirs(OASIS_LOG_DIR, exist_ok=True)
    cwd = os.getcwd()
    scratch = tempfile.mkdtemp(prefix="oasis-import-")
    os.chdir(scratch)
    try:
        import oasis
    finally:
        os.chdir(cwd)

    _redirect_file_handlers(lambda _, path: os.path.join(OASIS_LOG_DIR, os.path.basename(path)), mode="a")
    shutil.rmtree(scratch, ignore_errors=True)


_import_oasis()
