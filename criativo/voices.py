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
