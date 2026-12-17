"""Interface comum dos provedores de síntese de voz."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class VoiceParams:
    speed: float = 1.0        # 0.8 (calmo) a 1.25 (rápido)
    energy: float = 0.5       # 0 (contido) a 1 (animado)
    emotion: str = "neutral"  # neutral | warm | excited | confident
    pause_scale: float = 1.0  # multiplica as pausas entre frases
    intensity: float = 0.5    # 0 a 1: força da expressividade

    @classmethod
    def from_dict(cls, d: dict | None) -> "VoiceParams":
        d = d or {}
        known = {k: d[k] for k in ("speed", "energy", "emotion", "pause_scale", "intensity") if k in d}
        p = cls(**known)
        p.speed = min(max(float(p.speed), 0.7), 1.4)
        p.energy = min(max(float(p.energy), 0.0), 1.0)
        p.intensity = min(max(float(p.intensity), 0.0), 1.0)
        p.pause_scale = min(max(float(p.pause_scale), 0.3), 2.5)
        return p


@dataclass
class VoiceSpec:
    provider: str
    provider_voice_id: str = ""
    reference_audio: Path | None = None
    language: str = "pt-BR"
    extra: dict = field(default_factory=dict)


class TTSProvider(Protocol):
    name: str
    supports_native_speed: bool

    def synthesize(self, text: str, voice: VoiceSpec, params: VoiceParams, out_wav: Path) -> Path:
        """Gera um WAV mono com a fala de `text`."""
        ...


_REGISTRY: dict[str, type] = {}


def register(name: str):
    def deco(cls):
        _REGISTRY[name] = cls
        return cls
    return deco


_INSTANCES: dict[str, TTSProvider] = {}


def get_provider(name: str) -> TTSProvider:
    from . import chatterbox, kokoro  # noqa: F401  registra provedores

    if name not in _REGISTRY:
        raise KeyError(f"provedor de voz desconhecido: {name}")
    if name not in _INSTANCES:
        _INSTANCES[name] = _REGISTRY[name]()
    return _INSTANCES[name]


def register_instance(name: str, provider: TTSProvider) -> None:
    """Permite injetar um provedor (ex.: em testes ou integrações externas)."""
    _REGISTRY[name] = type(provider)
    _INSTANCES[name] = provider
