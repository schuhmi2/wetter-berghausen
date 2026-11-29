"""Write public endpoint configuration; reject missing or unsafe deployment values."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit


def config_source(url: str) -> str:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path != "/weather.json" or parsed.query or parsed.fragment
            or any(c.isspace() for c in url)):
        raise ValueError("WEATHER_API_URL must be an absolute HTTPS URL ending in /weather.json")
    return f"globalThis.WEATHER_API_URL = {json.dumps(url)};\n"


def main():
    try:
        source = config_source(os.environ.get("WEATHER_API_URL", ""))
    except ValueError as e:
        raise SystemExit(str(e)) from e
    path = Path(__file__).resolve().parents[1] / "site" / "config.js"
    path.write_text(source, encoding="utf-8")


if __name__ == "__main__":
    main()
