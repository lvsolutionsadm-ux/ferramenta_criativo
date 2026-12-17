"""Execução de ffmpeg/ffprobe com suporte a cancelamento."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Callable


class Cancelled(Exception):
    """A tarefa foi cancelada pelo usuário."""


class MediaError(RuntimeError):
    pass


def run(cmd: list[str], should_cancel: Callable[[], bool] | None = None, timeout: float = 1800) -> str:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    start = time.monotonic()
    while True:
        try:
            out, err = proc.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if should_cancel and should_cancel():
                proc.kill()
                proc.communicate()
                raise Cancelled()
            if time.monotonic() - start > timeout:
                proc.kill()
                proc.communicate()
                raise MediaError(f"tempo esgotado: {cmd[0]}")
    if proc.returncode != 0:
        raise MediaError(f"{cmd[0]} falhou ({proc.returncode}): {err[-2000:]}")
    return out + err


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise MediaError(f"arquivo de mídia inválido: {out.stderr.strip()[:500]}")
    data = json.loads(out.stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    info = {"duration": duration, "has_audio": audio is not None, "width": None, "height": None, "rotation": 0}
    if video:
        w, h = int(video["width"]), int(video["height"])
        rot = 0
        for sd in video.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        if abs(rot) in (90, 270):
            w, h = h, w
        info.update(width=w, height=h, rotation=rot)
    return info


def audio_duration(path: Path) -> float:
    return probe(path)["duration"]


def extract_audio_mp3(video: Path, out: Path, max_seconds: float = 240) -> Path | None:
    """Extrai o áudio em MP3 mono leve (para a IA ouvir). Retorna None se o vídeo não tem som."""
    if not probe(video)["has_audio"]:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
         "-t", str(max_seconds), str(out)])
    return out


def thumbnail(video: Path, out: Path, at: float = 0.5, width: int = 360) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(at, 0):.2f}", "-i", str(video), "-frames:v", "1",
         "-vf", f"scale={width}:-2", "-q:v", "4", str(out)])
    return out
