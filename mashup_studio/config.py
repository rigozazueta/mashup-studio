"""Configuration loaded from environment variables and an optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader: KEY=VALUE lines, '#' comments. Does not override existing env."""
    env_path = path or Path.cwd() / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class Config:
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-4-8"
    stem_library_dir: Path = field(default_factory=lambda: Path.home() / "Music" / "MixedInKey" / "Stems")
    ableton_host: str = "127.0.0.1"
    ableton_send_port: int = 11000
    ableton_receive_port: int = 11001
    suno_base_url: str = ""
    suno_api_key: str = ""

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        default_stem_dir = Path.home() / "Music" / "MixedInKey" / "Stems"
        stem_dir = os.environ.get("STEM_LIBRARY_DIR", "")
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-8"),
            stem_library_dir=Path(stem_dir).expanduser() if stem_dir else default_stem_dir,
            ableton_host=os.environ.get("ABLETON_OSC_HOST", "127.0.0.1"),
            ableton_send_port=int(os.environ.get("ABLETON_OSC_SEND_PORT", "11000")),
            ableton_receive_port=int(os.environ.get("ABLETON_OSC_RECEIVE_PORT", "11001")),
            suno_base_url=os.environ.get("SUNO_API_BASE_URL", "").rstrip("/"),
            suno_api_key=os.environ.get("SUNO_API_KEY", ""),
        )
