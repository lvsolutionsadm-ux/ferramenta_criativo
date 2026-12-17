import shutil
import subprocess
from pathlib import Path

import pytest


class EspeakProvider:
    """Provedor só para testes: usa espeak-ng (voz robótica, nunca usar em produção)."""
    name = "espeak-test"
    supports_native_speed = False

    def synthesize(self, text, voice, params, out_wav: Path) -> Path:
        subprocess.run(["espeak-ng", "-v", "pt-br", "-w", str(out_wav), text], check=True)
        return out_wav


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CRIATIVO_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("CRIATIVO_STORAGE_ROOT", str(tmp_path / "storage"))
    monkeypatch.setenv("CRIATIVO_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("CRIATIVO_EAGER_JOBS", "1")
    monkeypatch.setenv("CRIATIVO_SEED_VOICES", "0")
    from criativo.db import init_db, reset_engine

    reset_engine()
    init_db()
    if shutil.which("espeak-ng"):
        from criativo.voice.base import register_instance

        register_instance("espeak-test", EspeakProvider())
    yield tmp_path
    reset_engine()


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory) -> Path:
    """Vídeo de 18s com 3 cenas visualmente diferentes e som."""
    d = tmp_path_factory.mktemp("media")
    parts = []
    for i, color in enumerate(["black", "white", "darkblue"]):
        p = d / f"p{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=576x1024:d=6:r=30",
                        "-f", "lavfi", "-i", "sine=f=440:d=6", "-shortest", "-c:v", "libx264", "-c:a", "aac",
                        "-pix_fmt", "yuv420p", str(p)], check=True)
        parts.append(p)
    lst = d / "l.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    out = d / "esteira.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)],
                   check=True)
    return out
