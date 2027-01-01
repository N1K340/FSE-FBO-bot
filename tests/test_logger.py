# tests/test_logger.py
import logging
import re
import time
from logging.handlers import RotatingFileHandler

import pytest

from fse_pipeline import logger as log_mod


@pytest.fixture
def clean_logger():
    """Clear logger handlers before and after each test so tests never leak state."""
    target = log_mod.logger
    orig_handlers = list(target.handlers)
    orig_level = target.level
    orig_propagate = target.propagate

    for h in list(target.handlers):
        target.removeHandler(h)
        h.close()

    try:
        yield target
    finally:
        for h in list(target.handlers):
            target.removeHandler(h)
            h.close()
        target.setLevel(orig_level)
        target.propagate = orig_propagate
        for h in orig_handlers:
            target.addHandler(h)


def test_setup_logging_creates_utc_timestamped_file_and_console(clean_logger, tmp_path):
    configured = log_mod.setup_logging(log_dir=str(tmp_path), filename="bot.log")
    assert configured is clean_logger
    assert clean_logger.propagate is False
    assert clean_logger.level == logging.INFO
    assert len(clean_logger.handlers) == 2

    file_handlers = [h for h in clean_logger.handlers if isinstance(h, RotatingFileHandler)]
    assert len(file_handlers) == 1
    assert file_handlers[0].formatter.converter is time.gmtime

    configured.info("Test log entry")
    for h in clean_logger.handlers:
        h.flush()

    log_file = tmp_path / "bot.log"
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert re.search(
        r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC \| INFO\s+\| Test log entry$",
        content.strip(),
        re.MULTILINE,
    )


def test_setup_logging_is_idempotent(clean_logger, tmp_path):
    log_mod.setup_logging(log_dir=str(tmp_path), filename="bot.log")
    first_count = len(clean_logger.handlers)

    log_mod.setup_logging(log_dir=str(tmp_path), filename="other.log")
    assert len(clean_logger.handlers) == first_count


def test_setup_logging_respects_log_dir_env_var(clean_logger, tmp_path, monkeypatch):
    env_dir = tmp_path / "env_logs"
    monkeypatch.setenv("LOG_DIR", str(env_dir))

    log_mod.setup_logging(filename="custom.log")
    assert (env_dir / "custom.log").exists()


def test_setup_logging_handles_oserror_gracefully(clean_logger, monkeypatch, capsys):
    def _boom(self, *args, **kwargs):
        raise PermissionError("read-only filesystem")

    monkeypatch.setattr(log_mod.Path, "mkdir", _boom)

    configured = log_mod.setup_logging(log_dir="/nonexistent/readonly")
    assert configured is clean_logger
    assert len(configured.handlers) == 1
    assert not any(isinstance(h, RotatingFileHandler) for h in configured.handlers)

    out = capsys.readouterr().out
    assert "File logging disabled" in out


def test_setup_logging_configures_rotation_parameters(clean_logger, tmp_path):
    log_mod.setup_logging(
        log_dir=str(tmp_path),
        filename="rot.log",
        max_bytes=1234,
        backup_count=3,
        level=logging.DEBUG,
    )
    assert clean_logger.level == logging.DEBUG
    fh = next(h for h in clean_logger.handlers if isinstance(h, RotatingFileHandler))
    assert fh.maxBytes == 1234
    assert fh.backupCount == 3
