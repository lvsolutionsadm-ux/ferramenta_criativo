"""Análise visual local e gratuita com CLIP (roda em CPU).

Extrai quadros do vídeo em intervalos regulares e mede o quanto cada quadro combina com
uma descrição em português (ex.: "pessoa dobrando a esteira"). O planejador de cenas usa isso
para que a imagem mostre o que a narração está dizendo.

Instalação: pip install .[vision]
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

IMAGE_MODEL = "clip-ViT-B-32"
TEXT_MODEL = "sentence-transformers/clip-ViT-B-32-multilingual-v1"
_models: dict = {}


def available() -> bool:
    try:
        import sentence_transformers  # noqa: F401
        return True
    except ImportError:
        return False


def _model(name: str):
    if name not in _models:
        from sentence_transformers import SentenceTransformer

        _models[name] = SentenceTransformer(name, device="cpu")
    return _models[name]


def sample_frames(video: Path, out_dir: Path, step: float = 0.5) -> list[tuple[float, Path]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"fps=1/{step},scale=224:-2",
                    str(out_dir / "f%05d.jpg")], check=True)
    frames = sorted(out_dir.glob("f*.jpg"))
    return [((i + 0.5) * step, p) for i, p in enumerate(frames)]


def embed_images(paths: list[Path]) -> np.ndarray:
    from PIL import Image

    imgs = [Image.open(p).convert("RGB") for p in paths]
    e = _model(IMAGE_MODEL).encode(imgs, batch_size=16, convert_to_numpy=True, normalize_embeddings=True)
    return e.astype(np.float32)


def embed_texts(texts: list[str]) -> np.ndarray:
    e = _model(TEXT_MODEL).encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return e.astype(np.float32)


class FrameIndex:
    """Quadros de um vídeo com seus vetores visuais."""

    def __init__(self, times: np.ndarray, embs: np.ndarray):
        self.times = times
        self.embs = embs

    @classmethod
    def build(cls, video: Path, work: Path, step: float = 0.5) -> "FrameIndex":
        frames = sample_frames(video, work, step)
        if not frames:
            return cls(np.zeros(0), np.zeros((0, 512), dtype=np.float32))
        return cls(np.array([t for t, _ in frames]), embed_images([p for _, p in frames]))

    def scores(self, text_emb: np.ndarray) -> np.ndarray:
        return self.embs @ text_emb
