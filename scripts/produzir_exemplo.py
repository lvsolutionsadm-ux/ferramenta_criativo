"""Produz um criativo de exemplo de ponta a ponta, sem servidor (útil para validar a instalação).

    python scripts/produzir_exemplo.py --video a.mp4 --video b.mp4 --provider kokoro --voice pf_dora
"""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

os.environ.setdefault("CRIATIVO_EAGER_JOBS", "1")

from criativo import library  # noqa: E402
from criativo.db import init_db, session_scope  # noqa: E402
from criativo.models import AssetOrigin, Creative, Job, Offer, Product, Project, Voice  # noqa: E402
from criativo.pipeline import enqueue  # noqa: E402
from criativo.storage import get_storage  # noqa: E402

SCRIPT = {
    "angle": "praticidade / qualquer canto", "mode": "white",
    "title": "A esteira dobrável que cabe em qualquer canto",
    "badge": "Condição exclusiva no Saiba Mais",
    "lines": [
        {"text": "Essa é a esteira dobrável que cabe em qualquer canto da casa.", "role": "hook", "highlight": ["qualquer canto"], "fact_refs": [0]},
        {"text": "Você abre em segundos, treina no seu horário, e depois dobra e guarda.", "role": "demo", "highlight": ["guarda"], "fact_refs": [0]},
        {"text": "Tem painel digital com tempo, velocidade e calorias.", "role": "benefit", "highlight": ["painel"], "fact_refs": [1]},
        {"text": "Confira a condição exclusiva clicando em Saiba Mais.", "role": "cta"},
    ],
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", action="append", required=True, help="vídeo próprio/autorizado do produto")
    ap.add_argument("--authorized-by", default="administrador")
    ap.add_argument("--provider", default="kokoro")
    ap.add_argument("--voice", default="pf_dora")
    ap.add_argument("--edit-style", default="natural", choices=["natural", "dinamico"])
    ap.add_argument("--out", default="exemplo.mp4")
    a = ap.parse_args()

    init_db()
    with session_scope() as db:
        p = Product(name="Esteira dobrável", category="fitness em casa", facts=[
            {"text": "Dobrável, guarda em pouco espaço", "source": "ficha do fornecedor"},
            {"text": "Painel digital com tempo, velocidade, distância e calorias", "source": "ficha do fornecedor"},
        ])
        db.add(p); db.flush()
        db.add(Offer(product_id=p.id, show_price=False))
        for v in a.video:
            library.import_file(db, Path(v), Path(v).name, AssetOrigin.USER_UPLOAD, product_id=p.id,
                                authorized_by=a.authorized_by)
        voice = Voice(name=a.voice, provider=a.provider, provider_voice_id=a.voice)
        db.add(voice); db.flush()
        proj = Project(product_id=p.id, name="Exemplo", settings={"voice_id": voice.id, "edit_style": a.edit_style})
        db.add(proj); db.flush()
        c = Creative(project_id=proj.id, script=SCRIPT, angle=SCRIPT["angle"])
        db.add(c); db.flush()
        cid = c.id
    job_id = enqueue(cid)
    with session_scope() as db:
        job = db.get(Job, job_id)
        print("status:", job.status.value, job.error)
        c = db.get(Creative, cid)
        if c.output_key:
            get_storage().get_file(c.output_key, Path(a.out))
            print("vídeo:", a.out)


if __name__ == "__main__":
    main()
