"""Gera as imagens de título, selo de oferta e legendas (PNG com transparência)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..voice.narration import LineTiming, WordTiming
from .style import Style


@dataclass
class Overlay:
    path: Path
    x: int
    y: int
    start: float
    end: float


@dataclass
class CaptionChunk:
    words: list[WordTiming]
    start: float
    end: float

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def _norm(w: str) -> str:
    w = unicodedata.normalize("NFKD", w.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in w if not unicodedata.combining(c)))


def chunk_captions(lines: list[LineTiming], style: Style) -> list[CaptionChunk]:
    chunks: list[CaptionChunk] = []
    for line in lines:
        cur: list[WordTiming] = []
        for w in line.words:
            candidate = " ".join(x.text for x in cur + [w])
            if cur and (len(candidate) > style.caption_max_chars or len(cur) >= style.caption_max_words):
                chunks.append(CaptionChunk(cur, cur[0].start, cur[-1].end))
                cur = []
            cur.append(w)
            if w.text[-1] in ",.!?;:" and len(cur) >= 2:
                chunks.append(CaptionChunk(cur, cur[0].start, cur[-1].end))
                cur = []
        if cur:
            # evita uma palavra solta no fim: junta ao bloco anterior da mesma frase se couber
            if len(cur) == 1 and chunks and chunks[-1].words[-1] in line.words and \
                    len(chunks[-1].text + " " + cur[0].text) <= style.caption_max_chars + 6:
                chunks[-1].words.extend(cur)
                chunks[-1].end = cur[-1].end
            else:
                chunks.append(CaptionChunk(cur, cur[0].start, cur[-1].end))
    # cada legenda fica até a próxima começar (sem piscar entre blocos da mesma frase)
    for a, b in zip(chunks, chunks[1:]):
        if b.start - a.end < 0.45:
            a.end = b.start
    return chunks


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _wrap(text: str, font, max_w: int, draw: ImageDraw.ImageDraw) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _pill(lines: list[str], font, fg, bg, style: Style, underline: set[str] | None = None,
          accent=None) -> Image.Image:
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    asc, desc = font.getmetrics()
    line_h = asc + desc
    gap = int(line_h * 0.12)
    widths = [probe.textlength(l, font=font) for l in lines]
    w = int(max(widths)) + 2 * style.pad_x
    h = line_h * len(lines) + gap * (len(lines) - 1) + 2 * style.pad_y
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(style.radius, h // 2), fill=bg)
    y = style.pad_y
    for line, lw in zip(lines, widths):
        x = (w - lw) / 2
        if underline:
            cx = x
            for word in line.split(" "):
                ww = probe.textlength(word, font=font)
                d.text((cx, y), word, font=font, fill=fg)
                if _norm(word) in underline:
                    uy = y + asc + max(2, desc // 3)
                    d.rounded_rectangle([cx, uy, cx + ww, uy + max(5, font.size // 11)], radius=3, fill=accent)
                cx += ww + probe.textlength(" ", font=font)
        else:
            d.text((x, y), line, font=font, fill=fg)
        y += line_h + gap
    return img


def render_overlays(
    *,
    title: str,
    badge: str,
    chunks: list[CaptionChunk],
    highlights: set[str],
    duration: float,
    style: Style,
    font_path: str,
    out_dir: Path,
) -> list[Overlay]:
    out_dir.mkdir(parents=True, exist_ok=True)
    overlays: list[Overlay] = []
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_w = int(style.width * style.title_max_width) - 2 * style.pad_x
    y = int(style.height * style.title_y)

    if title:
        font = _font(font_path, style.title_font_size)
        img = _pill(_wrap(title, font, max_w, probe)[:2], font, style.title_fg, style.title_bg, style)
        p = out_dir / "title.png"
        img.save(p)
        overlays.append(Overlay(p, (style.width - img.width) // 2, y, 0.0, duration))
        y += img.height - 6
    if badge:
        font = _font(font_path, style.badge_font_size)
        img = _pill(_wrap(badge, font, max_w, probe)[:1], font, style.badge_fg, style.badge_bg, style)
        p = out_dir / "badge.png"
        img.save(p)
        overlays.append(Overlay(p, (style.width - img.width) // 2, y, 0.0, duration))

    cfont = _font(font_path, style.caption_font_size)
    cmax = int(style.width * 0.86) - 2 * style.pad_x
    for i, ch in enumerate(chunks):
        hl = {_norm(w.text) for w in ch.words} & highlights
        hl = set(list(hl)[:1])  # no máximo uma palavra destacada por legenda
        img = _pill(_wrap(ch.text, cfont, cmax, probe), cfont, style.caption_fg, style.caption_bg, style,
                    underline=hl, accent=style.caption_accent)
        p = out_dir / f"cap{i:03d}.png"
        img.save(p)
        cy = int(style.height * style.caption_y) - img.height // 2
        overlays.append(Overlay(p, (style.width - img.width) // 2, cy, ch.start, ch.end))
    return overlays


def normalize_highlights(words: list[str]) -> set[str]:
    out = set()
    for w in words:
        for part in w.split():
            out.add(_norm(part))
    return out


def write_srt(chunks: list[CaptionChunk], path: Path) -> Path:
    def ts(t: float) -> str:
        ms = int(round(t * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines = []
    for i, c in enumerate(chunks, start=1):
        lines += [str(i), f"{ts(c.start)} --> {ts(c.end)}", c.text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
