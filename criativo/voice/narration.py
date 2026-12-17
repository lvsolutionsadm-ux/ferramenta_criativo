"""Gera a narração completa a partir do roteiro, frase por frase, e calcula os tempos.

Cada frase é sintetizada separadamente. Assim sabemos exatamente onde cada frase
começa e termina, e as legendas e cortes ficam sincronizados com a fala.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from ..media.ffmpeg import run
from ..script import LineRole, Script
from .base import TTSProvider, VoiceParams, VoiceSpec

# Os modelos de voz não são seguros para uso simultâneo: uma frase por vez, mesmo com vários vídeos na fila.
TTS_LOCK = threading.Lock()

SR = 48000
LEAD_IN = 0.2
TAIL = 0.6
BASE_GAP = {LineRole.HOOK: 0.18, LineRole.CTA: 0.0}
DEFAULT_GAP = 0.28
GAP_BEFORE_CTA = 0.38


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


@dataclass
class LineTiming:
    index: int
    text: str
    start: float
    end: float
    words: list[WordTiming] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"index": self.index, "text": self.text, "start": round(self.start, 3), "end": round(self.end, 3),
                "words": [{"text": w.text, "start": round(w.start, 3), "end": round(w.end, 3)} for w in self.words]}


@dataclass
class Narration:
    path: Path
    duration: float
    lines: list[LineTiming]


def _clean_line(raw: Path, out: Path, tempo: float, should_cancel) -> Path:
    filters = [
        # corta silêncio do início e do fim, mantendo um respiro natural
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03",
        "areverse",
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.06",
        "areverse",
    ]
    if abs(tempo - 1.0) > 0.01:
        filters.append(f"atempo={tempo:.3f}")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", ",".join(filters), "-ac", "1", "-ar", str(SR), str(out)],
        should_cancel)
    return out


_WORD = re.compile(r"\S+")

_MONEY = re.compile(r"R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*|[0-9]+)(?:,([0-9]{1,2}))?", re.I)
_UNITS = [(re.compile(r"(\d)\s*km/h\b", re.I), r"\1 quilômetros por hora"),
          (re.compile(r"(\d)\s*kg\b", re.I), r"\1 quilos"),
          (re.compile(r"(\d)\s*cm\b", re.I), r"\1 centímetros"),
          (re.compile(r"(\d)\s*%"), r"\1 por cento"),
          (re.compile(r"(\d)\s*x\b", re.I), r"\1 vezes")]


def speakable(text: str) -> str:
    """Texto que vai para a voz: valores e unidades por extenso ("R$ 899,90" -> "899 reais e 90 centavos").
    A legenda continua mostrando o texto original."""
    def money(m: re.Match) -> str:
        reais = int(m.group(1).replace(".", ""))
        cents = int((m.group(2) or "0").ljust(2, "0"))
        out = f"{reais} {'real' if reais == 1 else 'reais'}"
        if cents:
            out += f" e {cents} {'centavo' if cents == 1 else 'centavos'}"
        return out

    text = _MONEY.sub(money, text)
    for pat, rep in _UNITS:
        text = pat.sub(rep, text)
    return text


def word_timings(text: str, start: float, end: float) -> list[WordTiming]:
    """Distribui o tempo da frase entre as palavras, proporcional ao tamanho e às pausas de pontuação."""
    words = _WORD.findall(text)
    if not words:
        return []
    weights = []
    for w in words:
        letters = len(re.sub(r"[^\wÀ-ÿ]", "", w)) or 1
        weight = 0.6 + letters
        if w[-1] in ",;:":
            weight += 2.5
        elif w[-1] in ".!?":
            weight += 3.5
        weights.append(weight)
    total = sum(weights)
    out, t = [], start
    for w, wt in zip(words, weights):
        d = (end - start) * wt / total
        out.append(WordTiming(w, t, t + d))
        t += d
    return out


def build_narration(
    script: Script,
    provider: TTSProvider,
    voice: VoiceSpec,
    params: VoiceParams,
    work_dir: Path,
    *,
    should_cancel: Callable[[], bool] | None = None,
    on_line: Callable[[int, int], None] | None = None,
) -> Narration:
    work_dir.mkdir(parents=True, exist_ok=True)
    tempo = 1.0 if provider.supports_native_speed else params.speed
    pieces: list[np.ndarray] = [np.zeros(int(LEAD_IN * SR), dtype=np.float32)]
    t = LEAD_IN
    timings: list[LineTiming] = []
    n = len(script.lines)
    for i, line in enumerate(script.lines):
        if should_cancel and should_cancel():
            from ..media.ffmpeg import Cancelled

            raise Cancelled()
        with TTS_LOCK:
            raw = provider.synthesize(speakable(line.text), voice, params, work_dir / f"line{i:02d}_raw.wav")
        clean = _clean_line(raw, work_dir / f"line{i:02d}.wav", tempo, should_cancel)
        audio, sr = sf.read(clean, dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        dur = len(audio) / sr
        timings.append(LineTiming(i, line.text, t, t + dur, word_timings(line.text, t, t + dur)))
        pieces.append(audio)
        t += dur
        if i < n - 1:
            nxt = script.lines[i + 1].role
            gap = GAP_BEFORE_CTA if nxt == LineRole.CTA else BASE_GAP.get(line.role, DEFAULT_GAP)
            gap *= params.pause_scale
            pieces.append(np.zeros(int(gap * SR), dtype=np.float32))
            t += gap
        if on_line:
            on_line(i + 1, n)
    pieces.append(np.zeros(int(TAIL * SR), dtype=np.float32))
    full = np.concatenate(pieces)
    out = work_dir / "narration.wav"
    sf.write(out, full, SR)
    return Narration(out, len(full) / SR, timings)


READ_WPS = 2.3  # palavras por segundo de leitura confortável na tela


def build_silent_narration(script: Script, work_dir: Path) -> Narration:
    """Sem narração: cada fala fica na tela o tempo de ser lida. Gera um áudio mudo com a duração total
    (a música, se houver, entra por cima)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    t = LEAD_IN
    timings: list[LineTiming] = []
    for i, line in enumerate(script.lines):
        dur = max(1.8, len(line.text.split()) / READ_WPS + 0.5)
        timings.append(LineTiming(i, line.text, t, t + dur, word_timings(line.text, t, t + dur)))
        t += dur + (0.15 if i < len(script.lines) - 1 else 0.0)
    total = t + TAIL
    out = work_dir / "narration.wav"
    sf.write(out, np.zeros(int(total * SR), dtype=np.float32), SR)
    return Narration(out, total, timings)
