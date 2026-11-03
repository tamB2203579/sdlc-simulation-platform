"""Logging utility configuration for console and rotating file output."""

import os
import sys
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import List


def _ensure_utf8_stdout():
    """Ensure stdout and stderr use UTF-8 encoding on Windows."""
    if sys.platform == 'win32':
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if hasattr(sys.stderr, 'reconfigure'):
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')


# Directory to store log files
LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'logs')


_handlers: List[logging.Handler] = []


def _shared_handlers() -> List[logging.Handler]:
    """File and console handlers used by every logger of this process, so one file has one writer."""
    if _handlers:
        return _handlers

    # Log formatters: detailed for files, concise for console
    detailed_formatter = logging.Formatter(
        '[%(asctime)s] %(levelname)s [%(name)s.%(funcName)s:%(lineno)d] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    simple_formatter = logging.Formatter(
        '[%(asctime)s] %(levelname)s: %(message)s',
        datefmt='%H:%M:%S'
    )

    # Rotating file handler (10 MB per file, max 5 backups)
    log_filename = datetime.now().strftime('%Y-%m-%d') + '.log'
    file_handler = RotatingFileHandler(
        os.path.join(LOG_DIR, log_filename),
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(detailed_formatter)

    # Console handler (INFO level and above)
    _ensure_utf8_stdout()
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(simple_formatter)

    _handlers.extend([file_handler, console_handler])
    return _handlers


def set_up_logger(name: str = 'lvtn', level: int = logging.DEBUG) -> logging.Logger:
    """Set up and configure a logger with file and console handlers."""
    os.makedirs(LOG_DIR, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Prevent logs from propagating to ancestor loggers
    logger.propagate = False

    # Avoid adding duplicate handlers if already configured
    if logger.handlers:
        return logger

    for handler in _shared_handlers():
        logger.addHandler(handler)

    return logger


def get_logger(name: str = "lvtn") -> logging.Logger:
    """Retrieve an existing logger or create one if not initialized."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        return set_up_logger(name)
    return logger


# Default logger instance
logger = set_up_logger()


# Convenience log functions mapping to default logger
def debug(msg: str, *args, **kwargs) -> None:
    logger.debug(msg, *args, **kwargs)

def info(msg: str, *args, **kwargs) -> None:
    logger.info(msg, *args, **kwargs)

def warning(msg: str, *args, **kwargs) -> None:
    logger.warning(msg, *args, **kwargs)

def error(msg: str, *args, **kwargs) -> None:
    logger.error(msg, *args, **kwargs)

def critical(msg: str, *args, **kwargs) -> None:
    logger.critical(msg, *args, **kwargs)
