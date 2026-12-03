"""
log_utils.py
轻量零第三方依赖的日志工具：
  1) 控制台 + 按日期滚动文件输出
  2) 统一核心凭证脱敏（Filter + Formatter 双重兜底）
  3) 无 import 副作用，支持显式初始化与测试重置
"""

import hashlib
import logging
import logging.handlers
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

_MIN_LITERAL_SECRET_LEN = 6

_URL_CREDENTIAL_PATTERNS = (
    re.compile(r"(access_token=)([^&\s]+)"),
    re.compile(r"(sign=)([^&\s]+)"),
    re.compile(r"(Bearer\s+)(\S+)", re.IGNORECASE),
)

_LOCK = threading.Lock()
_LOG_INITIALIZED = False
_SENSITIVE_SECRETS: set[str] = set()
_MANAGED_HANDLERS: list[logging.Handler] = []


def token_fingerprint(value: Optional[str], length: int = 6) -> str:
    """Return a short non-reversible SHA-256 prefix for debugging token mismatches."""
    if not value:
        return ""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def redact_text(text: str, secrets_to_mask: Iterable[str] = ()) -> str:
    """Mask known secrets (>= 6 chars) and credential patterns in log text."""
    if not text:
        return text
    masked = text
    # Sort longest-first so a shorter prefix cannot split a longer secret match.
    for secret in sorted(
        {s for s in secrets_to_mask if s and len(s) >= _MIN_LITERAL_SECRET_LEN},
        key=len,
        reverse=True,
    ):
        if secret in masked:
            masked = masked.replace(secret, "***")
    for pattern in _URL_CREDENTIAL_PATTERNS:
        masked = pattern.sub(r"\1***", masked)
    return masked


def _get_secrets_snapshot() -> tuple[str, ...]:
    with _LOCK:
        return tuple(_SENSITIVE_SECRETS)


def update_log_secrets(secrets: Iterable[str]) -> None:
    """Replace the active set of sensitive strings masked by logging filters."""
    cleaned = {s for s in secrets if s and s.strip()}
    with _LOCK:
        _SENSITIVE_SECRETS.clear()
        _SENSITIVE_SECRETS.update(cleaned)


class SensitiveDataFilter(logging.Filter):
    """Sanitize LogRecord messages before formatting so secrets never reach outputs."""

    def __init__(self, extra_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._extra_secrets = tuple(s for s in extra_secrets if s and s.strip())

    def filter(self, record: logging.LogRecord) -> bool:
        secrets_pool = _get_secrets_snapshot() + self._extra_secrets
        rendered = record.getMessage()
        redacted = redact_text(rendered, secrets_pool)
        if redacted != rendered or record.args:
            record.msg = redacted
            record.args = None
        return True


class RedactingFormatter(logging.Formatter):
    """Also mask formatted exception tracebacks and multi-line output."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_text(formatted, _get_secrets_snapshot())


def setup_logging(
    log_dir: Path | str = "logs",
    console_level: int | str = "INFO",
    file_level: int | str = "INFO",
    retention_days: int = 30,
    sensitive_values: Iterable[str] = (),
) -> None:
    """Initialize root console and daily rotating file handlers once per process."""
    global _LOG_INITIALIZED

    if sensitive_values:
        update_log_secrets(sensitive_values)

    with _LOCK:
        if _LOG_INITIALIZED:
            return

        target_dir = Path(log_dir)
        target_dir.mkdir(mode=0o750, parents=True, exist_ok=True)

        fmt = "%(asctime)s - %(levelname)s - %(name)s - %(message)s"
        date_fmt = "%Y-%m-%d %H:%M:%S"
        formatter = RedactingFormatter(fmt, datefmt=date_fmt)
        redaction_filter = SensitiveDataFilter()

        console = logging.StreamHandler(sys.stdout)
        console.setLevel(console_level)
        console.setFormatter(formatter)
        console.addFilter(redaction_filter)

        file_handler = logging.handlers.TimedRotatingFileHandler(
            filename=target_dir / f"{datetime.now():%Y-%m-%d}.log",
            when="midnight",
            interval=1,
            backupCount=retention_days,
            encoding="utf-8",
            delay=False,
        )
        file_handler.setLevel(file_level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redaction_filter)

        root = logging.getLogger()
        if root.level == logging.NOTSET or root.level > logging.DEBUG:
            root.setLevel(logging.DEBUG)
        root.addHandler(console)
        root.addHandler(file_handler)

        _MANAGED_HANDLERS.extend([console, file_handler])
        _LOG_INITIALIZED = True


def reset_logging() -> None:
    """Close and detach PushCat-managed handlers (primarily for isolated tests)."""
    global _LOG_INITIALIZED
    with _LOCK:
        root = logging.getLogger()
        for handler in _MANAGED_HANDLERS:
            root.removeHandler(handler)
            handler.close()
        _MANAGED_HANDLERS.clear()
        _SENSITIVE_SECRETS.clear()
        _LOG_INITIALIZED = False


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Return a standard logger without implicitly creating directories on import."""
    return logging.getLogger(name)
