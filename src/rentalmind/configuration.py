"""Read optional local settings without changing the process environment."""

from pathlib import Path


def read_dotenv(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    values = {}
    for line in text.splitlines():
        key, separator, value = line.strip().partition("=")
        key = key.strip()
        if separator and key and not key.startswith("#"):
            values[key] = value.strip().strip("\"'")
    return values
