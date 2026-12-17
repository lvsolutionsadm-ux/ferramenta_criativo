"""Biblioteca de vozes.

- Vozes prontas (Kokoro): só escolher.
- Vozes por MP3: o administrador envia um áudio de referência de uma pessoa que autorizou o uso.
  A plataforma gera falas novas com essa voz (Chatterbox, gratuito). Sem consentimento registrado,
  a voz não é usada.
- Em um lote, as vozes escolhidas são alternadas ou sorteadas entre os vídeos.
"""
from __future__ import annotations

import random
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .media.ffmpeg import probe
from .models import Voice
from .storage import get_storage

MIN_REF_SECONDS = 5.0
MAX_REF_SECONDS = 20.0


class VoiceError(Exception):
    pass


def prepare_reference(src: Path, out: Path) -> Path:
    """Converte o MP3 para WAV mono, tira silêncios das pontas e limita a duração."""
    info = probe(src)
    if info["duration"] < MIN_REF_SECONDS:
        raise VoiceError(f"o áudio de referência precisa ter pelo menos {MIN_REF_SECONDS:.0f} segundos de fala")
    af = ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
          "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
          "highpass=f=70,loudnorm=I=-18:TP=-2")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", af, "-ac", "1", "-ar", "24000",
                    "-t", str(MAX_REF_SECONDS), str(out)], check=True)
    return out


def add_cloned_voice(db: Session, *, name: str, reference: Path, consent_holder: str, declared_by: str,
                     consent_note: str, consent_proof: Path | None = None, gender: str = "",
                     default_params: dict | None = None) -> Voice:
    if not consent_holder.strip():
        raise VoiceError("informe o nome da pessoa dona da voz")
    if not (consent_proof or (declared_by.strip() and consent_note.strip())):
        raise VoiceError("registre a autorização: envie o termo ou descreva como a pessoa autorizou e quem declara")
    st = get_storage()
    with tempfile.TemporaryDirectory() as tmp:
        wav = prepare_reference(reference, Path(tmp) / "referencia.wav")  # valida antes de gravar
        v = Voice(name=name, provider="chatterbox", gender=gender, consent_holder=consent_holder.strip(),
                  consent_note=consent_note.strip(), consent_declared_by=declared_by.strip(),
                  consent_at=datetime.now(timezone.utc), default_params=default_params or {})
        db.add(v)
        db.flush()
        v.reference_audio_key = st.put_file(wav, f"voices/{v.id}/referencia.wav")
        st.put_file(reference, f"voices/{v.id}/original{reference.suffix.lower()}")
    if consent_proof is not None:
        v.consent_proof_key = st.put_file(consent_proof, f"voices/{v.id}/consentimento{consent_proof.suffix}")
    return v


# Vozes prontas do Kokoro em português (gratuitas, rodam no computador).
KOKORO_PRESETS = [
    {"provider_voice_id": "pf_dora", "name": "Dora", "gender": "feminina", "tags": ["feminina", "natural"]},
    {"provider_voice_id": "pm_alex", "name": "Alex", "gender": "masculina", "tags": ["masculina", "natural"]},
    {"provider_voice_id": "pm_santa", "name": "Santa", "gender": "masculina", "tags": ["masculina", "grave"]},
]
SAMPLE_TEXT = "Olá! Esta é uma amostra da minha voz. É assim que a narração dos seus criativos vai soar."


def seed_default_voices(db: Session) -> int:
    """Biblioteca vazia: cadastra as vozes prontas do Kokoro para a plataforma já funcionar."""
    from sqlalchemy import select

    if db.scalars(select(Voice).limit(1)).first() is not None:
        return 0
    for k, p in enumerate(KOKORO_PRESETS):
        db.add(Voice(name=p["name"], provider="kokoro", provider_voice_id=p["provider_voice_id"], gender=p["gender"],
                     tags=p["tags"], is_default=(k == 0), description="voz pronta do Kokoro"))
    return len(KOKORO_PRESETS)


def set_default(db: Session, voice: Voice) -> None:
    from sqlalchemy import select

    if not voice.active:
        raise VoiceError("a voz está desativada")
    for v in db.scalars(select(Voice).where(Voice.is_default.is_(True))):
        v.is_default = False
    voice.is_default = True


def replace_reference(db: Session, voice: Voice, reference: Path, consent_note: str = "", declared_by: str = "") -> Voice:
    """Troca o áudio de referência de uma voz clonada (a titular continua a mesma)."""
    if voice.provider != "chatterbox":
        raise VoiceError("só vozes criadas por áudio de referência podem ter o áudio substituído")
    st = get_storage()
    with tempfile.TemporaryDirectory() as tmp:
        wav = prepare_reference(reference, Path(tmp) / "referencia.wav")
        voice.reference_audio_key = st.put_file(wav, f"voices/{voice.id}/referencia.wav")
        st.put_file(reference, f"voices/{voice.id}/original{reference.suffix.lower()}")
    if consent_note.strip():
        voice.consent_note = (voice.consent_note + "\n" if voice.consent_note else "") + consent_note.strip()
    if declared_by.strip():
        voice.consent_declared_by = declared_by.strip()
    voice.sample_key = None  # a amostra antiga não vale mais
    return voice


def generate_sample(voice_id: str) -> str:
    """Gera (ou regenera) a amostra de áudio de uma voz e devolve a chave do arquivo."""
    from .db import session_scope
    from .pipeline import voice_is_usable
    from .voice.base import VoiceParams, VoiceSpec, get_provider
    from .voice.narration import TTS_LOCK

    with session_scope() as db:
        v = db.get(Voice, voice_id)
        if v is None:
            raise VoiceError("voz não encontrada")
        voice_is_usable(v)
        spec = VoiceSpec(v.provider, v.provider_voice_id, None, v.language)
        params = VoiceParams.from_dict(v.default_params)
        ref_key = v.reference_audio_key
    st = get_storage()
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        if ref_key:
            spec.reference_audio = st.get_file(ref_key, tmpd / "ref.wav")
        provider = get_provider(spec.provider)
        with TTS_LOCK:
            raw = provider.synthesize(SAMPLE_TEXT, spec, params, tmpd / "amostra_raw.wav")
        mp3 = tmpd / "amostra.mp3"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-ac", "1", "-b:a", "96k", str(mp3)], check=True)
        key = st.put_file(mp3, f"voices/{voice_id}/amostra.mp3")
    with session_scope() as db:
        db.get(Voice, voice_id).sample_key = key
    return key


def assign_voices(voice_ids: list[str], n: int, strategy: str = "alternar", seed: int | None = None) -> list[str]:
    """Distribui as vozes entre n vídeos. "alternar": 1, 2, 3, 1, 2...; "sortear": aleatório,
    sem repetir a mesma voz em vídeos seguidos e usando todas antes de repetir."""
    if not voice_ids:
        return []
    if strategy != "sortear":
        return [voice_ids[i % len(voice_ids)] for i in range(n)]
    rng = random.Random(seed)
    out: list[str] = []
    while len(out) < n:
        bag = voice_ids[:]
        rng.shuffle(bag)
        if out and len(bag) > 1 and bag[0] == out[-1]:
            bag[0], bag[1] = bag[1], bag[0]
        out.extend(bag)
    return out[:n]
