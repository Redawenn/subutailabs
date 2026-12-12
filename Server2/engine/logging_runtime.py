import logging
import os
from typing import Optional


LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s - %(message)s"


def _normalize_level(level: Optional[str]) -> int:
    raw = str(level or "").strip().upper()
    if raw == "DEBUG":
        return logging.DEBUG
    if raw == "INFO":
        return logging.INFO
    if raw == "WARNING":
        return logging.WARNING
    if raw == "ERROR":
        return logging.ERROR
    if raw == "CRITICAL":
        return logging.CRITICAL
    return logging.INFO


def configure_logging(*, level: Optional[str] = None, force: bool = False):
    resolved = _normalize_level(level or os.getenv("LOG_LEVEL", "INFO"))
    logging.basicConfig(
        level=resolved,
        format=LOG_FORMAT,
        force=force,
    )


def get_logger(name: Optional[str] = None) -> logging.Logger:
    configure_logging()
    if name is None:
        return logging.getLogger("ModelTrainer")
    return logging.getLogger(str(name))


def set_log_level(level: str):
    resolved = _normalize_level(level)
    root = logging.getLogger()
    if not root.handlers:
        configure_logging(level=level, force=True)
        return
    root.setLevel(resolved)
    for logger_name in list(logging.root.manager.loggerDict.keys()):
        logger = logging.getLogger(logger_name)
        logger.setLevel(resolved)
