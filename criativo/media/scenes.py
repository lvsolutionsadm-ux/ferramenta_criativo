"""Detecção de cenas (cortes) em vídeos, usando o filtro de cena do ffmpeg."""
from __future__ import annotations

import re
from pathlib import Path

from .ffmpeg import probe, run

_PTS = re.compile(r"pts_time:([0-9.]+)")


def detect_scenes(path: Path, threshold: float = 0.3, min_len: float = 0.8) -> list[dict]:
    """Retorna trechos contínuos [{start, end}] separados pelos cortes detectados."""
    duration = probe(path)["duration"]
    log = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-",
    ])
    cuts = sorted({float(m) for m in _PTS.findall(log)})
    bounds = [0.0] + [c for c in cuts if 0 < c < duration] + [duration]
    scenes: list[dict] = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a < min_len and scenes:
            scenes[-1]["end"] = round(b, 3)  # junta trechos muito curtos ao anterior
            continue
        scenes.append({"start": round(a, 3), "end": round(b, 3), "description": "", "tags": []})
    return scenes
