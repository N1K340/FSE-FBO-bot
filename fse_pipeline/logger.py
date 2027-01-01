# fse_pipeline/logger.py
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_NAME = "fse_bot"
logger = logging.getLogger(LOG_NAME)


def setup_logging(
    log_dir: str | None = None,
    filename: str = "fse_bot.log",
    max_bytes: int = 2_000_000,
    backup_count: int = 5,
    level: int = logging.INFO,
) -> logging.Logger:
    """Configures UTC-timestamped logging to stdout and a rotating log file."""
    if logger.handlers:
        return logger

    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s UTC | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    formatter.converter = time.gmtime

    # 1. Container stdout handler (captured by `docker logs`)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 2. Rotating file handler (persistent when ./logs is bind-mounted)
    target_dir = Path(log_dir or os.getenv("LOG_DIR", "logs"))
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            target_dir / filename,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError as e:
        logger.warning(f"File logging disabled (could not open {target_dir}): {e}")

    return logger
