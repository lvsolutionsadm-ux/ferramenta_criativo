"""Produz um criativo de exemplo de ponta a ponta, sem servidor (útil para validar a instalação).

    python scripts/produzir_exemplo.py --video a.mp4 --video b.mp4 --provider kokoro --voice pf_dora
"""
from __future__ import annotations

import argparse
import json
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
    "angle": "falta de tempo / caminhar em casa", "mode": "white",
    "title": "Caminhe sem sair de casa",
    "lines": [
        {"text": "Se você vive sem tempo pra academia, olha essa solução que cabe dentro de casa.", "role": "hook", "scene_hint": "pessoa caminhando na esteira dentro de casa"},
        {"text": "É uma esteira compacta: você liga, sobe e já começa a caminhar, no seu horário.", "role": "demo", "highlight": ["horário"], "scene_hint": "pessoa caminhando na esteira"},
        {"text": "Sem trânsito, sem mensalidade e sem depender de ninguém.", "role": "benefit", "highlight": ["mensalidade"]},
        {"text": "E quando termina, ela dobra e fica fininha pra guardar.", "role": "demo", "highlight": ["dobra"], "fact_refs": [0], "scene_hint": "pessoa dobrando a esteira"},
        {"text": "Encosta na parede e o espaço volta ao normal.", "role": "benefit", "fact_refs": [0], "scene_hint": "esteira dobrada no chão"},
        {"text": "O painel digital mostra tempo, velocidade, distância e calorias.", "role": "benefit", "highlight": ["painel"], "fact_refs": [1], "scene_hint": "painel digital da esteira"},
        {"text": "Quer caminhar de novo? É só abrir e subir.", "role": "demo", "scene_hint": "pessoa abrindo a esteira"},
        {"text": "Toque em Saiba Mais e confira a condição exclusiva.", "role": "cta", "scene_hint": "pessoa caminhando na esteira"},
    ],
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", action="append", required=True, help="vídeo próprio/autorizado do produto")
    ap.add_argument("--authorized-by", default="administrador")
    ap.add_argument("--provider", default="kokoro")
    ap.add_argument("--voice", default="pf_dora")
    ap.add_argument("--voice-mp3", help="voz clonada a partir de um MP3 autorizado (usa Chatterbox)")
    ap.add_argument("--consent-holder", default="", help="dona da voz do --voice-mp3")
    ap.add_argument("--consent-declared-by", default="", help="quem declara a autorização")
    ap.add_argument("--consent-note", default="", help="como a pessoa autorizou")
    ap.add_argument("--edit-style", default="natural", choices=["natural", "dinamico"])
    ap.add_argument("--out", default="exemplo.mp4")
    ap.add_argument("--layout", choices=["legenda", "oferta"], help="formato: título + legenda, ou título + oferta")
    ap.add_argument("--title", default="", help="título do topo (formatos legenda/oferta)")
    ap.add_argument("--promo-price", type=float)
    ap.add_argument("--original-price", type=float)
    ap.add_argument("--discount", type=float)
    ap.add_argument("--offer-text", help="texto de oferta (precisa bater com a oferta cadastrada)")
    ap.add_argument("--script", help="roteiro em JSON (\"$0\", \"$1\"... = vídeos na ordem de --video)")
    a = ap.parse_args()

    init_db()
    with session_scope() as db:
        p = Product(name="Esteira dobrável", category="fitness em casa", facts=[
            {"text": "Dobrável, guarda em pouco espaço", "source": "ficha do fornecedor"},
            {"text": "Painel digital com tempo, velocidade, distância e calorias", "source": "ficha do fornecedor"},
        ])
        db.add(p); db.flush()
        has_price = a.promo_price is not None or a.original_price is not None
        db.add(Offer(product_id=p.id, show_price=has_price, promo_price=a.promo_price,
                     original_price=a.original_price, discount_pct=a.discount))
        ids = []
        for v in a.video:
            ids.append(library.import_file(db, Path(v), Path(v).name, AssetOrigin.USER_UPLOAD, product_id=p.id,
                                           authorized_by=a.authorized_by).id)
        script = json.loads(Path(a.script).read_text()) if a.script else SCRIPT
        script.pop("_nota", None)
        if a.layout:
            script["title"] = a.title or script.get("title", "")
            for line in script["lines"]:
                line["tag"] = ""
            if a.layout == "oferta":
                script["badge"] = a.offer_text or ""
        for line in script["lines"]:
            ref = line.get("asset_id")
            if isinstance(ref, str) and ref.startswith("$"):
                line["asset_id"] = ids[int(ref[1:])]
        if a.voice_mp3:
            from criativo.voices import add_cloned_voice

            voice = add_cloned_voice(db, name=Path(a.voice_mp3).stem, reference=Path(a.voice_mp3),
                                     consent_holder=a.consent_holder, declared_by=a.consent_declared_by,
                                     consent_note=a.consent_note)
        else:
            voice = Voice(name=a.voice, provider=a.provider, provider_voice_id=a.voice)
            db.add(voice); db.flush()
        proj = Project(product_id=p.id, name="Exemplo", settings={"voice_id": voice.id, "edit_style": a.edit_style,
                                                                 **({"layout": a.layout} if a.layout else {})})
        db.add(proj); db.flush()
        c = Creative(project_id=proj.id, script=script, angle=script.get("angle", ""))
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
