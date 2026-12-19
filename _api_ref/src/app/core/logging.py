"""Application logging setup."""

import logging
import re
import sys
from typing import Any

TOKEN_REGEX = re.compile(r"([?&]token=)[^&\s\"']+", re.IGNORECASE)


class SensitiveTokenFilter(logging.Filter):
    """Scrub sensitive capability tokens from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and "token=" in record.msg.lower():
            record.msg = TOKEN_REGEX.sub(r"\1[REDACTED]", record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: (
                        TOKEN_REGEX.sub(r"\1[REDACTED]", v)
                        if isinstance(v, str)
                        else v
                    )
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    TOKEN_REGEX.sub(r"\1[REDACTED]", a)
                    if isinstance(a, str)
                    else a
                    for a in record.args
                )
        return True


def configure_logging(log_level: str = "INFO") -> logging.Logger:
    """Configure root and application loggers without exposing sensitive data."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
        stream=sys.stdout,
        force=True,
    )

    redacting_filter = SensitiveTokenFilter()
    for handler in logging.root.handlers:
        handler.addFilter(redacting_filter)

    app_logger = logging.getLogger("app")
    app_logger.setLevel(level)
    app_logger.addFilter(redacting_filter)
    return app_logger
