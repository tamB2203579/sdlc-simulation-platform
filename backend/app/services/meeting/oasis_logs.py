"""Import OASIS with its log files written to a simulation directory instead of ./log in the working directory."""

import logging
import os
import shutil
import tempfile
from typing import Callable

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
    """Import OASIS from a scratch directory, then park its file handlers on this process's null device.

    The handlers stay registered so use_simulation_log_dir can swap them for the run's files. Until a
    run redirects them nothing is written and no log directory is created anywhere.
    """
    cwd = os.getcwd()
    scratch = tempfile.mkdtemp(prefix="oasis-import-")
    os.chdir(scratch)
    try:
        import oasis
    finally:
        os.chdir(cwd)

    _redirect_file_handlers(lambda _, __: os.devnull, mode="w")
    shutil.rmtree(scratch, ignore_errors=True)


_import_oasis()
