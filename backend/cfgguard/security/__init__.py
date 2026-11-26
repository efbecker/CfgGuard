import re

_PATTERNS = [
    re.compile(r"(?i)(password|passwd|secret|token|key)(\s*[=:]\s*|\s+)(\S+)"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"),
]


def redact(text: str) -> str:
    """Mascara segredos em textos de log."""
    text = _PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    return _PATTERNS[1].sub(r"\1***", text)
