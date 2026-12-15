"""Deterministic redaction for text crossing public or durable boundaries."""

import re

_PII = re.compile(
    r"(?<![0-9A-Za-z_-])(?:1[3-9]\d{9}|\d{17}[\dXx]|\d{16,19})(?![0-9A-Za-z_-])"
    r"|[\w.+-]+@[\w.-]+\.[a-z]{2,}"
    r"|(?:密码|口令|家庭住址|详细地址|详细门牌|password|api[_ -]?key|token)\s*[:：=]\s*[^\n,，;；}]+"
    r"|\bsk-[a-z0-9_-]{12,}", re.IGNORECASE,
)


def redact_pii(value):
    if isinstance(value, dict):
        return {redact_pii(k): redact_pii(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redact_pii(item) for item in value)
    if isinstance(value, (str, int, float)) and _PII.search(str(value)):
        return _PII.sub("[REDACTED]", str(value))
    return value


def contains_pii(value):
    return redact_pii(value) != value
