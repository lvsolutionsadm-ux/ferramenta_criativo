"""Chatterbox Multilingual (Resemble AI): código aberto, licença MIT, inclui português
e clona a voz a partir de um áudio de referência AUTORIZADO.

Instalação: pip install .[chatterbox]. Em CPU funciona, mas é lento; com GPU fica rápido.
"""
from __future__ import annotations

from pathlib import Path

from .base import VoiceParams, VoiceSpec, register

EMOTION_BOOST = {"neutral": 0.0, "warm": 0.05, "confident": 0.1, "excited": 0.2}


@register("chatterbox")
class ChatterboxProvider:
    name = "chatterbox"
    supports_native_speed = False

    def __init__(self) -> None:
        self._model = None

    def _get(self):
        if self._model is None:
            import torch
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS

            device = "cuda" if torch.cuda.is_available() else "cpu"
            self._model = ChatterboxMultilingualTTS.from_pretrained(device=device)
        return self._model

    def synthesize(self, text: str, voice: VoiceSpec, params: VoiceParams, out_wav: Path) -> Path:
        import torchaudio

        model = self._get()
        # exaggeration controla a expressividade; valores altos soam forçados, então limitamos.
        exaggeration = 0.3 + 0.35 * params.intensity + 0.15 * params.energy + EMOTION_BOOST.get(params.emotion, 0.0)
        exaggeration = min(exaggeration, 0.85)
        # cfg_weight menor deixa a fala mais solta; compensa a expressividade alta.
        cfg_weight = 0.5 - 0.2 * max(0.0, exaggeration - 0.5)
        kwargs = {"language_id": "pt", "exaggeration": exaggeration, "cfg_weight": cfg_weight}
        if voice.reference_audio is not None:
            kwargs["audio_prompt_path"] = str(voice.reference_audio)
        wav = model.generate(text, **kwargs)
        torchaudio.save(str(out_wav), wav, model.sr)
        return out_wav
