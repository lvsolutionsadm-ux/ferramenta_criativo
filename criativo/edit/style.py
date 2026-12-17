"""Estilo visual padrão, baseado nos criativos de referência que vendem.

- Selo de contexto no topo (ex.: "⏰ SEM TEMPO?", "CONDIÇÃO EXCLUSIVA"), troca por seção do vídeo.
- Legenda curta (2 a 3 palavras) no terço inferior, acompanhando a fala.
  Estilo "karaoke": texto branco com contorno e a palavra falada destacada num bloco colorido.
  Estilo "pill": caixa branca com texto escuro e uma palavra sublinhada.
- Um elemento de apoio por vez (✅ benefício, ⏰ horário, rótulo, botão "Saiba mais" no CTA).
- Sem transições, zooms ou efeitos: só um surgimento rápido dos elementos.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    width: int = 1080
    height: int = 1920
    fps: int = 30

    accent: tuple = (124, 58, 237, 255)      # roxo das referências
    accent_fg: tuple = (255, 255, 255, 255)

    title_font_size: int = 58
    title_bg: tuple = (17, 17, 17, 225)
    title_fg: tuple = (255, 255, 255, 255)
    title_y: float = 0.085
    title_max_width: float = 0.80

    tag_font_size: int = 62
    tag_y: float = 0.15

    badge_font_size: int = 54
    badge_bg: tuple = (240, 90, 40, 255)        # laranja de oferta
    badge_fg: tuple = (255, 255, 255, 255)

    caption_style: str = "karaoke"           # karaoke | pill | limpa
    caption_font_size: int = 72
    caption_bg: tuple = (255, 255, 255, 240)
    caption_fg: tuple = (20, 20, 20, 255)
    caption_accent: tuple = (224, 69, 123, 255)  # sublinhado no estilo pill
    caption_y: float = 0.72
    caption_max_chars: int = 18
    caption_max_words: int = 3

    # preço na tela (estúdio): pequeno, claro e só no fim do vídeo
    price_font_size: int = 56
    price_bg: tuple = (255, 255, 255, 240)
    price_fg: tuple = (17, 17, 17, 255)
    price_y: float = 0.81

    callout_font_size: int = 52
    callout_y: float = 0.30
    button_y: float = 0.60

    pad_x: int = 30
    pad_y: int = 16
    radius: int = 26
    pop_in: float = 0.12                     # surgimento rápido dos selos e elementos

    music_volume: float = 0.08


DEFAULT_STYLE = Style()


# Estúdio: legenda limpa (sem caixa colorida), título discreto e pouco elemento na tela.
STUDIO_STYLE = Style(caption_style="limpa", caption_font_size=64, caption_max_chars=22, caption_max_words=4,
                     caption_y=0.70, title_font_size=50, title_y=0.075,
                     title_max_width=0.92)
