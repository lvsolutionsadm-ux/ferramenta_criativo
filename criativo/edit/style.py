"""Estilo visual padrão: limpo, legível e discreto.

Uma fonte, no máximo duas cores de destaque, sem animações. O título fica no topo,
as legendas no terço inferior e nada cobre o centro da tela, onde o produto aparece.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    width: int = 1080
    height: int = 1920
    fps: int = 30

    title_font_size: int = 54
    title_bg: tuple = (17, 17, 17, 225)
    title_fg: tuple = (255, 255, 255, 255)
    title_y: float = 0.085            # fração da altura (topo do bloco)
    title_max_width: float = 0.80

    badge_font_size: int = 42
    badge_bg: tuple = (240, 90, 40, 255)
    badge_fg: tuple = (255, 255, 255, 255)

    caption_font_size: int = 58
    caption_bg: tuple = (255, 255, 255, 240)
    caption_fg: tuple = (20, 20, 20, 255)
    caption_accent: tuple = (230, 40, 70, 255)   # sublinhado da palavra destacada
    caption_y: float = 0.70           # centro vertical da legenda
    caption_max_chars: int = 22
    caption_max_words: int = 4

    pad_x: int = 30
    pad_y: int = 16
    radius: int = 26

    # O áudio original dos vídeos é sempre descartado: ele pode ter a voz de outra pessoa
    # ou música de terceiros. A trilha final tem só a narração (e música autorizada, se houver).
    music_volume: float = 0.08


DEFAULT_STYLE = Style()
