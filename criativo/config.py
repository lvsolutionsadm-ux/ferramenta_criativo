"""Configuração por variáveis de ambiente (prefixo CRIATIVO_)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(f"CRIATIVO_{name}", default)


def _find_font(candidates: list[str]) -> str:
    for c in candidates:
        if Path(c).exists():
            return c
    return candidates[0]


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///data/criativo.db"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"))
    storage_backend: str = field(default_factory=lambda: _env("STORAGE", "local"))  # local | s3
    storage_root: Path = field(default_factory=lambda: Path(_env("STORAGE_ROOT", "data/storage")))
    s3_bucket: str = field(default_factory=lambda: _env("S3_BUCKET", ""))
    work_dir: Path = field(default_factory=lambda: Path(_env("WORK_DIR", "data/work")))
    # Fonte das legendas e títulos. Inter é livre (OFL) e está no pacote fonts-inter.
    font_bold: str = field(default_factory=lambda: _env("FONT_BOLD", _find_font([
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ])))
    default_tts: str = field(default_factory=lambda: _env("DEFAULT_TTS", "kokoro"))
    # Executa as tarefas no próprio processo (útil em testes e desenvolvimento sem Redis).
    eager_jobs: bool = field(default_factory=lambda: _env("EAGER_JOBS", "0") == "1")


def get_settings() -> Settings:
    return Settings()
