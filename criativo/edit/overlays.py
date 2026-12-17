"""Gera as imagens de título, selos, elementos de apoio e legendas (PNG com transparência)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..voice.narration import LineTiming, WordTiming
from .style import Style

EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
CALLOUT_ICON = {"check": "✅", "clock": "⏰", "label": "", "button": ""}


@dataclass
class Overlay:
    path: Path
    x: int
    y: int
    start: float
    end: float
    fade: float = 0.0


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
            if len(cur) == 1 and chunks and chunks[-1].words[-1] in line.words and \
                    len(chunks[-1].text + " " + cur[0].text) <= style.caption_max_chars + 6:
                chunks[-1].words.extend(cur)
                chunks[-1].end = cur[-1].end
            else:
                chunks.append(CaptionChunk(cur, cur[0].start, cur[-1].end))
    for a, b in zip(chunks, chunks[1:]):
        if b.start - a.end < 0.45:
            a.end = b.start
    return chunks


# ---------- desenho ----------

def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


@lru_cache(maxsize=32)
def _emoji(ch: str, size: int) -> Image.Image | None:
    try:
        f = ImageFont.truetype(EMOJI_FONT, 109)
    except OSError:
        return None
    img = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((0, 0), ch, font=f, embedded_color=True)
    bbox = img.getbbox()
    if not bbox:
        return None
    img = img.crop(bbox)
    return img.resize((int(img.width * size / img.height), size), Image.LANCZOS)


def _split_icon(text: str) -> tuple[str, str]:
    """Separa um emoji no começo do texto ("⏰ SEM TEMPO?" -> ("⏰", "SEM TEMPO?"))."""
    text = text.strip()
    if text and (ord(text[0]) > 0x2300):
        parts = text.split(" ", 1)
        icon = parts[0]
        return icon, (parts[1] if len(parts) > 1 else "")
    return "", text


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


_PROBE = ImageDraw.Draw(Image.new("RGBA", (10, 10)))


def _pill(lines: list[str], font, fg, bg, style: Style, underline: set[str] | None = None,
          accent=None, icon: str = "") -> Image.Image:
    asc, desc = font.getmetrics()
    line_h = asc + desc
    gap = int(line_h * 0.12)
    icon_img = _emoji(icon, int(asc * 0.95)) if icon else None
    icon_w = icon_img.width + int(font.size * 0.3) if icon_img else 0
    widths = [_PROBE.textlength(l, font=font) for l in lines]
    w = int(max(widths)) + icon_w + 2 * style.pad_x
    h = line_h * len(lines) + gap * (len(lines) - 1) + 2 * style.pad_y
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(style.radius, h // 2), fill=bg)
    if icon_img:
        img.alpha_composite(icon_img, (style.pad_x, style.pad_y + (line_h - icon_img.height) // 2))
    y = style.pad_y
    for line, lw in zip(lines, widths):
        x = icon_w + (w - icon_w - lw) / 2
        if underline:
            cx = x
            for word in line.split(" "):
                ww = _PROBE.textlength(word, font=font)
                d.text((cx, y), word, font=font, fill=fg)
                if _norm(word) in underline:
                    uy = y + asc + max(2, desc // 3)
                    d.rounded_rectangle([cx, uy, cx + ww, uy + max(5, font.size // 11)], radius=3, fill=accent)
                cx += ww + _PROBE.textlength(" ", font=font)
        else:
            d.text((x, y), line, font=font, fill=fg)
        y += line_h + gap
    return img


def _karaoke(words: list[str], active: int, font, style: Style) -> Image.Image:
    """Texto branco com contorno; a palavra falada ganha um bloco na cor de destaque."""
    asc, desc = font.getmetrics()
    space = _PROBE.textlength(" ", font=font)
    widths = [_PROBE.textlength(w, font=font) for w in words]
    pad = int(font.size * 0.16)
    w = int(sum(widths) + space * (len(words) - 1)) + 2 * pad + 8
    h = asc + desc + 2 * pad + 8
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    # sombra suave para ler sobre qualquer fundo
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    x = pad + 4
    for word, ww in zip(words, widths):
        sd.text((x, pad + 6), word, font=font, fill=(0, 0, 0, 170))
        x += ww + space
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4)))
    d = ImageDraw.Draw(img)
    x = pad + 4
    for i, (word, ww) in enumerate(zip(words, widths)):
        if i == active:
            d.rounded_rectangle([x - pad * 0.6, pad * 0.4, x + ww + pad * 0.6, h - pad * 0.4 - 4],
                                radius=int(font.size * 0.18), fill=style.accent)
        d.text((x, pad + 2), word, font=font, fill=(255, 255, 255, 255),
               stroke_width=0 if i == active else 3, stroke_fill=(0, 0, 0, 200))
        x += ww + space
    return img


def _clean(lines: list[str], font, style: Style) -> Image.Image:
    """Legenda limpa: texto branco com contorno fino e sombra suave, sem caixa e sem piscar."""
    asc, desc = font.getmetrics()
    line_h = asc + desc
    stroke = max(3, font.size // 16)
    widths = [_PROBE.textlength(l, font=font) for l in lines]
    pad = stroke + 10
    w = int(max(widths)) + 2 * pad
    h = line_h * len(lines) + 2 * pad
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for k, (line, lw) in enumerate(zip(lines, widths)):
        sd.text(((w - lw) / 2 + 2, pad + k * line_h + 4), line, font=font, fill=(0, 0, 0, 190))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(5)))
    d = ImageDraw.Draw(img)
    for k, (line, lw) in enumerate(zip(lines, widths)):
        d.text(((w - lw) / 2, pad + k * line_h), line, font=font, fill=(255, 255, 255, 255),
               stroke_width=stroke, stroke_fill=(0, 0, 0, 230))
    return img


def _cursor(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([2, 2, size - 3, size - 3], outline=(255, 255, 255, 255), width=max(3, size // 12))
    r = size // 4
    c = size // 2
    d.ellipse([c - r, c - r, c + r, c + r], fill=(255, 255, 255, 255))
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
    line_timings: list[LineTiming] | None = None,
    tags: list[str] | None = None,
    callouts: list | None = None,
    show_captions: bool = True,
    price: str = "",
    price_start: float | None = None,
) -> list[Overlay]:
    out_dir.mkdir(parents=True, exist_ok=True)
    overlays: list[Overlay] = []
    max_w = int(style.width * style.title_max_width) - 2 * style.pad_x
    y = int(style.height * style.title_y)
    W = style.width

    def save(img: Image.Image, name: str) -> Path:
        p = out_dir / name
        img.save(p)
        return p

    if title:
        font = _font(font_path, style.title_font_size)
        img = _pill(_wrap(title, font, max_w, _PROBE)[:2], font, style.title_fg, style.title_bg, style)
        overlays.append(Overlay(save(img, "title.png"), (W - img.width) // 2, y, 0.0, duration))
        y += img.height - 6
    if badge:
        font = _font(font_path, style.badge_font_size)
        img = _pill(_wrap(badge, font, max_w, _PROBE)[:1], font, style.badge_fg, style.badge_bg, style)
        overlays.append(Overlay(save(img, "badge.png"), (W - img.width) // 2, y, 0.0, duration))
        y += img.height
    # o selo de contexto fica abaixo do título e do selo de oferta, nunca por cima deles
    tag_top = int(style.height * style.tag_y)
    if title or badge:
        tag_top = max(tag_top, y + style.pad_y)

    lines = line_timings or []
    # selos de contexto por seção: cada selo vale da sua fala até a próxima fala com selo
    if tags and lines:
        font = _font(font_path, style.tag_font_size)
        marks = [(i, t) for i, t in enumerate(tags) if t]
        for k, (i, text) in enumerate(marks):
            start = 0.0 if k == 0 else lines[i].start
            end = lines[marks[k + 1][0]].start if k + 1 < len(marks) else duration
            icon, label = _split_icon(text)
            img = _pill([label.upper()], font, style.accent_fg, style.accent, style, icon=icon)
            overlays.append(Overlay(save(img, f"tag{k:02d}.png"), (W - img.width) // 2,
                                    tag_top, start, end, style.pop_in))

    # elementos de apoio: aparecem junto com a fala e somem quando ela termina
    if callouts and lines:
        font = _font(font_path, style.callout_font_size)
        for i, co in enumerate(callouts):
            if co is None:
                continue
            lt = lines[i]
            end = lines[i + 1].start if i + 1 < len(lines) else duration
            if co.kind == "button":
                bfont = _font(font_path, int(style.callout_font_size * 1.2))
                img = _pill([co.text], bfont, style.accent_fg, style.accent, style)
                cur = _cursor(int(img.height * 0.55))
                canvas = Image.new("RGBA", (img.width + cur.width // 2, img.height + cur.height // 3), (0, 0, 0, 0))
                canvas.alpha_composite(img, (0, 0))
                canvas.alpha_composite(cur, (img.width - cur.width // 2, img.height - cur.height // 2 - 4))
                img = canvas
                yy = int(style.height * (co.y or style.button_y))
                # o botão entra no meio da frase do CTA, como um toque na tela
                start = lt.start + (lt.end - lt.start) * 0.35
            else:
                icon = CALLOUT_ICON.get(co.kind, "")
                img = _pill([co.text], font, style.caption_fg, (255, 255, 255, 245), style, icon=icon)
                yy = int(style.height * (co.y or style.callout_y))
                start = lt.start
            overlays.append(Overlay(save(img, f"callout{i:02d}.png"), (W - img.width) // 2, yy, start, end,
                                    style.pop_in))

    cfont = _font(font_path, style.caption_font_size)
    cy0 = int(style.height * style.caption_y)
    # preço: discreto, abaixo da legenda, só a partir do argumento de compra (não o vídeo todo)
    if price:
        pfont = _font(font_path, style.price_font_size)
        img = _pill([price], pfont, style.price_fg, style.price_bg, style)
        py = int(style.height * (style.price_y if show_captions else style.caption_y))
        start = price_start if price_start is not None else duration * 0.6
        overlays.append(Overlay(save(img, "price.png"), (W - img.width) // 2, py - img.height // 2,
                                max(0.0, min(start, duration - 1.0)), duration, style.pop_in))
    for i, ch in enumerate(chunks if show_captions else []):
        if style.caption_style == "limpa":
            cmax = int(W * 0.86)
            img = _clean(_wrap(ch.text, cfont, cmax, _PROBE)[:2], cfont, style)
            overlays.append(Overlay(save(img, f"cap{i:03d}.png"), (W - img.width) // 2, cy0 - img.height // 2,
                                    ch.start, ch.end))
        elif style.caption_style == "karaoke":
            words = [w.text for w in ch.words]
            for j, wt in enumerate(ch.words):
                img = _karaoke(words, j, cfont, style)
                start = ch.start if j == 0 else wt.start
                end = ch.words[j + 1].start if j + 1 < len(ch.words) else ch.end
                overlays.append(Overlay(save(img, f"cap{i:03d}_{j}.png"), (W - img.width) // 2,
                                        cy0 - img.height // 2, start, end))
        else:
            hl = {_norm(w.text) for w in ch.words} & highlights
            hl = set(list(hl)[:1])
            cmax = int(W * 0.86) - 2 * style.pad_x
            img = _pill(_wrap(ch.text, cfont, cmax, _PROBE), cfont, style.caption_fg, style.caption_bg, style,
                        underline=hl, accent=style.caption_accent)
            overlays.append(Overlay(save(img, f"cap{i:03d}.png"), (W - img.width) // 2, cy0 - img.height // 2,
                                    ch.start, ch.end))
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
