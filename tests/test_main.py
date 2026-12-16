"""Проверка безопасного логирования токенов."""

import logging
import sys

from main import SecretRedactionFilter


def test_secret_redaction_filter_covers_message_and_traceback():
    secret = "private-token-value"
    try:
        raise ValueError(f"request failed for {secret}")
    except ValueError:
        exception_info = sys.exc_info()

    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=f"request URL includes {secret}",
        args=(),
        exc_info=exception_info,
    )

    assert SecretRedactionFilter([secret]).filter(record)
    assert secret not in record.getMessage()
    assert record.exc_text is not None
    assert secret not in record.exc_text
