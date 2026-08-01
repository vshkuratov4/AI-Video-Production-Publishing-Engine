"""
Structured logging setup: console output + a rotating log file.

Every module calls `get_logger(__name__)` to obtain a standard-library
logger; the first call configures the shared handlers (console + file), and
every subsequent call just returns a logger for that module's name.
"""
import logging
import os
from logging.handlers import RotatingFileHandler

from config import settings

_CONFIGURED = False


def get_logger(name: str) -> logging.Logger:
    """Get a module-scoped logger, configuring shared handlers on first use.

    Args:
        name: Logger name, conventionally the calling module's `__name__`.

    Returns:
        logging.Logger: A logger writing to both stdout and a rotating file
        under `LOG_DIR` (5 MB per file, 5 backups retained).
    """
    global _CONFIGURED
    if not _CONFIGURED:
        os.makedirs(settings.LOG_DIR, exist_ok=True)
        root = logging.getLogger()
        root.setLevel(logging.INFO)

        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
        )

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)

        file_handler = RotatingFileHandler(
            os.path.join(settings.LOG_DIR, "pipeline.log"),
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

        _CONFIGURED = True

    return logging.getLogger(name)
