"""Renderização programática em 9:16 com ffmpeg.

Etapa 1: cada trecho é recortado, enquadrado em 1080x1920 (preenche a tela, sem tarjas) e normalizado.
Etapa 2: os trechos são unidos com corte seco, as imagens de título/legendas entram por cima e o
áudio final é só a narração (e música autorizada, se houver). O som original é descartado.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..media.ffmpeg import run
from .overlays import Overlay
from .planner import EditSpec
from .style import Style


def _render_segment(src: Path, src_in: float, dur: float, out: Path, style: Style, should_cancel) -> Path:
    vf = (f"scale={style.width}:{style.height}:force_original_aspect_ratio=increase,"
          f"crop={style.width}:{style.height},setsar=1,fps={style.fps},format=yuv420p")
    out = out.with_suffix(".mov")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{src_in:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
         "-vf", vf, "-map", "0:v:0", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
         "-t", f"{dur:.3f}", str(out)], should_cancel)
    return out


def render_video(
    spec: EditSpec,
    sources: dict[str, Path],
    overlays: list[Overlay],
    narration_wav: Path,
    out_path: Path,
    work_dir: Path,
    style: Style,
    *,
    music: Path | None = None,
    should_cancel: Callable[[], bool] | None = None,
    on_progress: Callable[[float], None] | None = None,
    silent_narration: bool = False,
) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    n = len(spec.segments)
    for i, seg in enumerate(spec.segments):
        clips.append(_render_segment(sources[seg.asset_id], seg.src_in, seg.duration, work_dir / f"seg{i:03d}.mp4",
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
        if ov.fade > 0:
            inputs += ["-loop", "1", "-framerate", str(style.fps), "-t", f"{ov.end:.3f}", "-i", str(ov.path)]
        else:
            inputs += ["-i", str(ov.path)]

    parts = []
    last = "0:v"
    for k, ov in enumerate(overlays):
        src = f"{ov_first + k}:v"
        if ov.fade > 0:
            parts.append(f"[{src}]format=rgba,fade=in:st={ov.start:.3f}:d={ov.fade:.3f}:alpha=1[o{k}]")
            src = f"o{k}"
        tag = f"v{k}"
        # imagem única: repete o quadro; imagem em loop (com surgimento): some ao terminar
        eof = "pass" if ov.fade > 0 else "repeat"
        parts.append(f"[{last}][{src}]overlay={ov.x}:{ov.y}:eof_action={eof}:"
                     f"enable='between(t,{ov.start:.3f},{ov.end:.3f})'[{tag}]")
        last = tag
    vout = last if overlays else "0:v"

    # Narração normalizada para o padrão de redes sociais. O som original não entra.
    if silent_narration:
        parts.append("[1:a]aformat=channel_layouts=stereo[nar]")
    else:
        parts.append("[1:a]aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=9[nar]")
    if music is not None:
        # sem narração a música é o único som: fica num volume moderado, não no fundo
        vol = 0.35 if silent_narration else style.music_volume
        parts.append(f"[{music_idx}:a]aformat=channel_layouts=stereo,volume={vol}[mus]")
        parts.append("[nar][mus]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]")
    else:
        parts.append("[nar]alimiter=limit=0.95[aout]")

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
