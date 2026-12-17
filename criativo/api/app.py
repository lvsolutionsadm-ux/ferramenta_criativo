"""API HTTP da plataforma.

    uvicorn criativo.api.app:app --reload
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import select

from .. import library
from ..compliance import check_script
from ..db import init_db, session_scope
from ..jobs import TERMINAL, request_cancel
from ..models import Asset, AssetOrigin, Creative, Job, Offer, Product, Project, Voice
from ..pipeline import effective_offer, effective_settings, enqueue
from ..script import Script
from ..storage import LocalStorage, get_storage
from .schemas import (AuthorizeIn, CreativeChange, CreativeIn, GenerateIn, OfferIn, ProductIn, ProjectIn,
                      ReferenceIn)

@asynccontextmanager
async def _lifespan(_app):
    init_db()
    yield


app = FastAPI(title="Inteligência Criativa", version="0.1.0", lifespan=_lifespan)


def _row(obj) -> dict:
    out = {}
    for c in obj.__table__.columns:
        v = getattr(obj, c.name)
        if hasattr(v, "value"):
            v = v.value
        elif isinstance(v, datetime):
            v = v.isoformat()
        out[c.name] = v
    return out


def _get(db, model, id_: str):
    obj = db.get(model, id_)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} não encontrado")
    return obj


def _save_upload(up: UploadFile, dir_: Path) -> Path:
    dir_.mkdir(parents=True, exist_ok=True)
    dest = dir_ / Path(up.filename or "arquivo").name
    with dest.open("wb") as f:
        shutil.copyfileobj(up.file, f)
    return dest


# ---------- Produtos e ofertas ----------

@app.post("/products")
def create_product(body: ProductIn):
    with session_scope() as db:
        p = Product(**body.model_dump(exclude={"facts"}), facts=[f.model_dump() for f in body.facts])
        db.add(p)
        db.flush()
        return _row(p)


@app.get("/products/{product_id}")
def get_product(product_id: str):
    with session_scope() as db:
        p = _get(db, Product, product_id)
        return {**_row(p), "offers": [_row(o) for o in p.offers]}


@app.patch("/products/{product_id}")
def update_product(product_id: str, body: ProductIn):
    with session_scope() as db:
        p = _get(db, Product, product_id)
        for k, v in body.model_dump(exclude={"facts"}).items():
            setattr(p, k, v)
        p.facts = [f.model_dump() for f in body.facts]
        return _row(p)


@app.put("/products/{product_id}/offer")
def set_offer(product_id: str, body: OfferIn):
    """Define a oferta vigente. A anterior fica desativada (histórico preservado)."""
    with session_scope() as db:
        p = _get(db, Product, product_id)
        for o in p.offers:
            o.active = False
        o = Offer(product_id=p.id, active=True, **body.model_dump())
        db.add(o)
        db.flush()
        return _row(o)


# ---------- Biblioteca de materiais ----------

@app.post("/assets/upload")
def upload_asset(
    file: UploadFile = File(...),
    origin: AssetOrigin = Form(...),
    product_id: str | None = Form(None),
    license_type: str = Form(""),
    authorization_note: str = Form(""),
    authorized_by: str = Form(""),
    source_url: str = Form(""),
    proof: UploadFile | None = File(None),
):
    with tempfile.TemporaryDirectory() as tmp:
        src = _save_upload(file, Path(tmp))
        proof_path = _save_upload(proof, Path(tmp) / "prova") if proof is not None else None
        try:
            with session_scope() as db:
                a = library.import_file(
                    db, src, file.filename or src.name, origin,
                    product_id=product_id, license_type=license_type, authorization_note=authorization_note,
                    authorized_by=authorized_by, source_url=source_url, proof_file=proof_path,
                )
                return _row(a)
        except library.AuthorizationError as e:
            raise HTTPException(422, str(e))


@app.post("/assets/reference")
def add_reference(body: ReferenceIn):
    with session_scope() as db:
        return _row(library.register_reference(db, body.url, body.note, body.product_id))


@app.post("/assets/{asset_id}/authorize")
def authorize_asset(asset_id: str, body: AuthorizeIn):
    with session_scope() as db:
        a = _get(db, Asset, asset_id)
        try:
            library.authorize(db, a, body.authorized_by, body.note, body.license_type, expires_at=body.expires_at)
        except library.AuthorizationError as e:
            raise HTTPException(422, str(e))
        return _row(a)


@app.get("/assets")
def list_assets(product_id: str | None = None):
    with session_scope() as db:
        q = select(Asset)
        if product_id:
            q = q.where(Asset.product_id == product_id)
        return [_row(a) for a in db.scalars(q.order_by(Asset.created_at))]


# ---------- Vozes ----------

@app.post("/voices")
def create_voice(
    name: str = Form(...),
    provider: str = Form("kokoro"),
    provider_voice_id: str = Form(""),
    gender: str = Form(""),
    language: str = Form("pt-BR"),
    default_params: str = Form("{}"),
    reference_audio: UploadFile | None = File(None),
    consent_holder: str = Form(""),
    consent_declared_by: str = Form(""),
    consent_note: str = Form(""),
    consent_proof: UploadFile | None = File(None),
):
    """Cadastra uma voz. Com reference_audio (MP3/WAV), vira uma voz clonada com consentimento registrado."""
    from ..voices import VoiceError, add_cloned_voice

    with tempfile.TemporaryDirectory() as tmp, session_scope() as db:
        if reference_audio is not None:
            ref = _save_upload(reference_audio, Path(tmp))
            proof = _save_upload(consent_proof, Path(tmp) / "consentimento") if consent_proof is not None else None
            try:
                v = add_cloned_voice(db, name=name, reference=ref, consent_holder=consent_holder,
                                     declared_by=consent_declared_by, consent_note=consent_note, consent_proof=proof,
                                     gender=gender, default_params=json.loads(default_params))
            except VoiceError as e:
                raise HTTPException(422, str(e))
        else:
            v = Voice(name=name, provider=provider, provider_voice_id=provider_voice_id, gender=gender,
                      language=language, default_params=json.loads(default_params))
            db.add(v)
            db.flush()
        return _row(v)


@app.delete("/voices/{voice_id}")
def deactivate_voice(voice_id: str):
    """Desativa a voz (o histórico de criativos que a usaram é mantido)."""
    with session_scope() as db:
        v = _get(db, Voice, voice_id)
        v.active = False
        return _row(v)


@app.get("/voices")
def list_voices():
    with session_scope() as db:
        return [_row(v) for v in db.scalars(select(Voice).where(Voice.active.is_(True)))]


# ---------- Projetos e criativos ----------

@app.post("/projects")
def create_project(body: ProjectIn):
    with session_scope() as db:
        _get(db, Product, body.product_id)
        p = Project(**body.model_dump())
        db.add(p)
        db.flush()
        return _row(p)


@app.get("/projects/{project_id}")
def get_project(project_id: str):
    with session_scope() as db:
        p = _get(db, Project, project_id)
        return {**_row(p), "creatives": [_row(c) for c in sorted(p.creatives, key=lambda c: (c.slot, c.version))]}


@app.patch("/projects/{project_id}/settings")
def update_project_settings(project_id: str, changes: dict):
    with session_scope() as db:
        p = _get(db, Project, project_id)
        p.settings = {**(p.settings or {}), **changes}
        return _row(p)


@app.post("/projects/{project_id}/creatives")
def create_creative(project_id: str, body: CreativeIn):
    with session_scope() as db:
        p = _get(db, Project, project_id)
        slot = body.slot or (max((c.slot for c in p.creatives), default=0) + 1)
        c = Creative(project_id=p.id, slot=slot, version=1, angle=body.script.angle,
                     script=body.script.model_dump(mode="json"), settings=body.settings)
        db.add(c)
        db.flush()
        return _row(c)


@app.post("/creatives/{creative_id}/versions")
def new_version(creative_id: str, body: CreativeChange):
    """Cria uma nova versão mudando só o que foi pedido; o resto é mantido."""
    with session_scope() as db:
        prev = _get(db, Creative, creative_id)
        script = body.script.model_dump(mode="json") if body.script else dict(prev.script)
        for field in ("title", "badge", "mode"):
            val = getattr(body, field)
            if val is not None:
                script[field] = val
        Script.model_validate(script)
        latest = max((c.version for c in prev.project.creatives if c.slot == prev.slot), default=prev.version)
        c = Creative(project_id=prev.project_id, parent_id=prev.id, slot=prev.slot, version=latest + 1,
                     angle=script.get("angle", prev.angle), script=script,
                     settings={**(prev.settings or {}), **body.settings})
        db.add(c)
        db.flush()
        return _row(c)


@app.post("/creatives/{creative_id}/check")
def check_creative(creative_id: str):
    with session_scope() as db:
        c = _get(db, Creative, creative_id)
        project = c.project
        product = db.get(Product, project.product_id)
        offer = effective_offer(product, effective_settings(project, c))
        return [i.as_dict() for i in check_script(Script.model_validate(c.script), product, offer)]


@app.post("/creatives/{creative_id}/produce")
def produce_creative(creative_id: str):
    with session_scope() as db:
        _get(db, Creative, creative_id)
    job_id = enqueue(creative_id)
    return job_status(job_id)


@app.get("/creatives/{creative_id}")
def get_creative(creative_id: str):
    with session_scope() as db:
        c = _get(db, Creative, creative_id)
        out = _row(c)
        st = get_storage()
        out["video_url"] = st.url(c.output_key) if c.output_key else None
        out["subtitles_url"] = st.url(c.subtitles_key) if c.subtitles_key else None
        return out


# ---------- Inteligência criativa ----------

@app.post("/products/{product_id}/analyze")
def analyze_product_endpoint(product_id: str):
    from ..intel.llm import LLMError
    from ..intel.product_analysis import analyze_product

    with session_scope() as db:
        p = _get(db, Product, product_id)
        offer = next((o for o in p.offers if o.active), None)
        try:
            p.analysis = analyze_product(p, offer).model_dump()
        except LLMError as e:
            raise HTTPException(502, str(e))
        return p.analysis


@app.post("/assets/{asset_id}/analyze")
def analyze_asset_endpoint(asset_id: str):
    from ..config import get_settings
    from ..generation import ensure_video_analysis
    from ..intel.llm import LLMError

    with session_scope() as db, tempfile.TemporaryDirectory(dir=None) as tmp:
        a = _get(db, Asset, asset_id)
        name = db.get(Product, a.product_id).name if a.product_id else ""
        a.analysis = {}
        try:
            ensure_video_analysis(db, a, name, Path(tmp))
        except (LLMError, library.AuthorizationError) as e:
            raise HTTPException(422, str(e))
        return {"analysis": a.analysis, "scenes": a.scenes}


@app.post("/projects/{project_id}/generate")
def generate_creatives(project_id: str, body: GenerateIn):
    """Gera N criativos com estratégias diferentes (e já produz os vídeos, se produce=true)."""
    from ..generation import enqueue_generation

    with session_scope() as db:
        _get(db, Project, project_id)
    job_id = enqueue_generation(project_id, body.model_dump())
    return job_status(job_id)


# ---------- Tarefas ----------

@app.get("/jobs/{job_id}")
def job_status(job_id: str):
    with session_scope() as db:
        return _row(_get(db, Job, job_id))


@app.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    try:
        return _row(request_cancel(job_id))
    except KeyError:
        raise HTTPException(404, "tarefa não encontrada")


@app.get("/jobs/{job_id}/events")
async def job_events(job_id: str):
    """Progresso em tempo real (Server-Sent Events)."""
    async def stream():
        last = None
        while True:
            data = job_status(job_id)
            snap = (data["status"], data["progress"], data["step"])
            if snap != last:
                yield f"data: {json.dumps(data)}\n\n"
                last = snap
            if data["status"] in {s.value for s in TERMINAL}:
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/files/{key:path}")
def get_file(key: str):
    st = get_storage()
    if not isinstance(st, LocalStorage):
        raise HTTPException(404)
    try:
        p = st.path(key)
    except ValueError:
        raise HTTPException(400, "caminho inválido")
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


# ---------- Listagens usadas pela interface web ----------

@app.get("/health")
def health():
    return {"ok": True, "app": "criativo"}


@app.get("/products")
def list_products():
    with session_scope() as db:
        out = []
        for p in db.scalars(select(Product).order_by(Product.created_at.desc())):
            offer = next((o for o in p.offers if o.active), None)
            out.append({**_row(p), "offer": _row(offer) if offer else None})
        return out


@app.get("/projects")
def list_projects(product_id: str | None = None):
    with session_scope() as db:
        q = select(Project)
        if product_id:
            q = q.where(Project.product_id == product_id)
        return [_row(p) for p in db.scalars(q.order_by(Project.created_at.desc()))]


@app.get("/creatives")
def list_creatives(project_id: str | None = None, limit: int = 100):
    with session_scope() as db:
        q = select(Creative)
        if project_id:
            q = q.where(Creative.project_id == project_id)
        st = get_storage()
        out = []
        for c in db.scalars(q.order_by(Creative.created_at.desc()).limit(min(limit, 500))):
            row = _row(c)
            row["video_url"] = st.url(c.output_key) if c.output_key else None
            out.append(row)
        return out


@app.get("/jobs")
def list_jobs(limit: int = 30):
    with session_scope() as db:
        return [_row(j) for j in db.scalars(select(Job).order_by(Job.created_at.desc()).limit(min(limit, 200)))]


# ---------- Interface web (pasta web/) ----------

_WEB = Path(__file__).resolve().parents[2] / "web"
if _WEB.is_dir():
    from fastapi.responses import RedirectResponse
    from fastapi.staticfiles import StaticFiles

    app.mount("/app", StaticFiles(directory=_WEB, html=True), name="web")

    @app.get("/", include_in_schema=False)
    def _root():
        return RedirectResponse("/app/")
