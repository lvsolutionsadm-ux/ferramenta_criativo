"""Kokoro: TTS neural leve, código aberto (Apache 2.0), roda em CPU. Não clona voz.

Vozes em português: pf_dora (feminina), pm_alex e pm_santa (masculinas).
Instalação: pip install .[kokoro]  (requer espeak-ng no sistema)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from .base import VoiceParams, VoiceSpec, register

SAMPLE_RATE = 24000


@register("kokoro")
class KokoroProvider:
    name = "kokoro"
    supports_native_speed = True

    def __init__(self) -> None:
        self._pipeline = None

    def _get(self):
        if self._pipeline is None:
            from kokoro import KPipeline

            self._pipeline = KPipeline(lang_code="p", repo_id="hexgrad/Kokoro-82M")
        return self._pipeline

    def synthesize(self, text: str, voice: VoiceSpec, params: VoiceParams, out_wav: Path) -> Path:
        pipe = self._get()
        # Kokoro não tem controle de emoção; energia vira um leve ajuste de ritmo.
        speed = params.speed * (0.97 + 0.08 * params.energy)
        chunks = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipe(text, voice=voice.provider_voice_id or "pf_dora", speed=speed)]
        if not chunks:
            raise RuntimeError("Kokoro não gerou áudio")
        sf.write(out_wav, np.concatenate(chunks), SAMPLE_RATE)
        return out_wav
