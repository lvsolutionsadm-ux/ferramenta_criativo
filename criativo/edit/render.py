"""Renderização programática em 9:16 com ffmpeg.

Etapa 1: cada trecho é recortado, enquadrado em 1080x1920 (preenche a tela, sem tarjas) e normalizado.
Etapa 2: os trechos são unidos com corte seco, as imagens de título/legendas entram por cima e o
áudio final mistura a narração com o som original bem baixo (e música opcional).
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..media.ffmpeg import run
from .overlays import Overlay
from .planner import EditSpec
from .style import Style


def _render_segment(src: Path, has_audio: bool, src_in: float, dur: float, out: Path, style: Style,
                    should_cancel) -> Path:
    vf = (f"scale={style.width}:{style.height}:force_original_aspect_ratio=increase,"
          f"crop={style.width}:{style.height},setsar=1,fps={style.fps},format=yuv420p")
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{src_in:.3f}", "-t", f"{dur:.3f}", "-i", str(src)]
    if not has_audio:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-vf", vf, "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
            "-af", "aresample=48000,aformat=channel_layouts=stereo",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "pcm_s16le",
            "-t", f"{dur:.3f}", str(out).replace(".mp4", ".mov")]
    out = Path(str(out).replace(".mp4", ".mov"))
    run(cmd, should_cancel)
    return out


def render_video(
    spec: EditSpec,
    sources: dict[str, tuple[Path, bool]],
    overlays: list[Overlay],
    narration_wav: Path,
    out_path: Path,
    work_dir: Path,
    style: Style,
    *,
    music: Path | None = None,
    should_cancel: Callable[[], bool] | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    n = len(spec.segments)
    for i, seg in enumerate(spec.segments):
        src, has_audio = sources[seg.asset_id]
        clips.append(_render_segment(src, has_audio, seg.src_in, seg.duration, work_dir / f"seg{i:03d}.mp4",
                                     style, should_cancel))
        if on_progress:
            on_progress(0.7 * (i + 1) / n)

    concat_list = work_dir / "concat.txt"
    concat_list.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    base = work_dir / "base.mov"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(base)],
        should_cancel)

    inputs = ["-i", str(base), "-i", str(narration_wav)]
    idx = 2
    if music is not None:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        music_idx = idx
        idx += 1
    ov_first = idx
    for ov in overlays:
        inputs += ["-i", str(ov.path)]

    parts = []
    last = "0:v"
    for k, ov in enumerate(overlays):
        tag = f"v{k}"
        parts.append(f"[{last}][{ov_first + k}:v]overlay={ov.x}:{ov.y}:enable='between(t,{ov.start:.3f},{ov.end:.3f})'[{tag}]")
        last = tag
    vout = last if overlays else "0:v"

    # Narração normalizada para o padrão de redes sociais; som original baixo por baixo.
    parts.append("[1:a]aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=9[nar]")
    parts.append(f"[0:a]volume={style.original_audio_volume}[orig]")
    mix_inputs = "[nar][orig]"
    count = 2
    if music is not None:
        parts.append(f"[{music_idx}:a]aformat=channel_layouts=stereo,volume={style.music_volume}[mus]")
        mix_inputs += "[mus]"
        count += 1
    parts.append(f"{mix_inputs}amix=inputs={count}:duration=first:normalize=0,alimiter=limit=0.95[aout]")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts),
           "-map", f"[{vout}]" if overlays else "0:v", "-map", "[aout]",
           "-t", f"{spec.duration:.3f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(style.fps),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out_path)]
    run(cmd, should_cancel)
    if on_progress:
        on_progress(1.0)
    return out_path
