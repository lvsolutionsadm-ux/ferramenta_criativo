"""API da interface web (prefixo /api): estúdio, análise de criativos, vozes, galeria e painel."""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import library
from ..ad_review import ANALYSIS_STAGES, create_analysis
from ..db import session_scope
from ..jobs import request_cancel
from ..media.ffmpeg import MediaError, thumbnail
from ..models import AdAnalysis, Asset, AssetOrigin, Creative, Job, JobStatus, Product, Project, Voice
from ..storage import get_storage
from ..studio import STAGES, StudioError, confirm, create_production, import_user_video, production_assets, revise

router = APIRouter(prefix="/api")

MAX_VIDEO_MB = 500


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def _save(up: UploadFile, dir_: Path) -> Path:
    dir_.mkdir(parents=True, exist_ok=True)
    name = Path(up.filename or "arquivo").name or "arquivo"
    dest = dir_ / name
    with dest.open("wb") as f:
        shutil.copyfileobj(up.file, f)
    return dest


def _url(key: str | None) -> str | None:
    return get_storage().url(key) if key else None


# ---------- materiais ----------

def asset_view(a: Asset) -> dict:
    st = get_storage()
    thumb = f"assets/{a.id}/capa.jpg"
    return {"id": a.id, "filename": a.filename, "duration": a.duration, "width": a.width, "height": a.height,
            "size_bytes": a.size_bytes, "kind": a.kind, "url": _url(a.storage_key),
            "thumb_url": st.url(thumb) if st.exists(thumb) else None, "analyzed": bool(a.analysis),
            "created_at": _iso(a.created_at)}


@router.post("/uploads/video")
def upload_video(file: UploadFile = File(...), declared: bool = Form(False)):
    if not declared:
        raise HTTPException(422, "confirme que você tem direito de usar este vídeo")
    with tempfile.TemporaryDirectory() as tmp:
        src = _save(file, Path(tmp))
        size = src.stat().st_size
        if size > MAX_VIDEO_MB * 1024 * 1024:
            raise HTTPException(413, f"vídeo muito grande (máximo {MAX_VIDEO_MB} MB)")
        try:
            with session_scope() as db:
                a = import_user_video(db, src, file.filename or src.name)
                if a.kind != "video":
                    raise HTTPException(422, "o arquivo não tem imagem de vídeo")
                a.size_bytes = size
                try:
                    cap = thumbnail(src, Path(tmp) / "capa.jpg", at=min(1.0, (a.duration or 2) / 3))
                    get_storage().put_file(cap, f"assets/{a.id}/capa.jpg")
                except MediaError:
                    pass
                return asset_view(a)
        except MediaError:
            raise HTTPException(422, "não foi possível ler este arquivo de vídeo")


@router.post("/uploads/music")
def upload_music(file: UploadFile = File(...), declared: bool = Form(False)):
    if not declared:
        raise HTTPException(422, "confirme que você tem direito de usar esta música")
    with tempfile.TemporaryDirectory() as tmp:
        src = _save(file, Path(tmp))
        try:
            with session_scope() as db:
                a = library.import_file(db, src, file.filename or src.name, AssetOrigin.USER_UPLOAD,
                                        authorized_by="usuário da plataforma",
                                        authorization_note="música enviada pelo usuário, que declarou ter licença de uso",
                                        detect=False)
                a.size_bytes = src.stat().st_size
                return asset_view(a)
        except MediaError:
            raise HTTPException(422, "não foi possível ler este arquivo de áudio")


def _used_asset_ids(db) -> set[str]:
    used = set()
    for p in db.scalars(select(Project)):
        s = p.settings or {}
        used.update(s.get("asset_ids") or [])
        if s.get("music_asset_id"):
            used.add(s["music_asset_id"])
    return used


@router.delete("/uploads/{asset_id}")
def delete_upload(asset_id: str):
    with session_scope() as db:
        a = db.get(Asset, asset_id)
        if a is None:
            return {"ok": True}
        if asset_id in _used_asset_ids(db):
            return {"ok": True, "kept": True}  # já faz parte de uma produção: fica guardado para a galeria
        db.delete(a)
    get_storage().delete_prefix(f"assets/{asset_id}")
    return {"ok": True}


# ---------- estúdio ----------

class ProductionIn(BaseModel):
    video_ids: list[str] = Field(min_length=2, max_length=2)
    settings: dict = Field(default_factory=dict)


@router.post("/productions")
def new_production(body: ProductionIn):
    try:
        project_id, job_id = create_production(body.video_ids, body.settings)
    except (StudioError, library.AuthorizationError) as e:
        raise HTTPException(422, str(e))
    return {"project_id": project_id, "job_id": job_id}


@router.post("/productions/{project_id}/confirm")
def confirm_production(project_id: str):
    try:
        return {"job_id": confirm(project_id)}
    except StudioError as e:
        raise HTTPException(404, str(e))


def _voice_names(db) -> dict[str, str]:
    return {v.id: v.name for v in db.scalars(select(Voice))}


def creative_view(db, c: Creative, project: Project | None = None, voices: dict | None = None) -> dict:
    project = project or db.get(Project, c.project_id)
    product = db.get(Product, project.product_id)
    voices = voices if voices is not None else _voice_names(db)
    st = get_storage()
    cover = f"creatives/{c.id}/capa.jpg"
    edit = c.edit_spec or {}
    s = c.settings or {}
    voice_id = edit.get("voice_id") or s.get("voice_id")
    return {
        "id": c.id, "project_id": c.project_id, "version": c.version, "slot": c.slot, "parent_id": c.parent_id,
        "created_at": _iso(c.created_at), "product": product.name if product else "",
        "title": (c.script or {}).get("title", ""), "angle": c.angle,
        "copy": [{"text": l["text"], "role": l.get("role")} for l in (c.script or {}).get("lines", [])],
        "voice": voices.get(voice_id, "") if s.get("narration_on", True) else "sem narração",
        "settings": {k: s.get(k) for k in ("copy_mode", "title_on", "narration_on", "captions_on", "price_on",
                                            "price_text", "title_text")},
        "strategy": s.get("strategy", {}), "action": s.get("action", ""),
        "warnings": [w for w in (s.get("warnings") or []) if w.get("level") == "warning"],
        "duration": edit.get("duration"),
        "video_url": _url(c.output_key), "subtitles_url": _url(c.subtitles_key),
        "thumb_url": st.url(cover) if c.output_key and st.exists(cover) else None,
        "kind": project.kind or "",
    }


def job_view(j: Job | None) -> dict | None:
    if j is None:
        return None
    stages = ANALYSIS_STAGES if j.kind == "analysis" else STAGES
    return {"id": j.id, "kind": j.kind, "status": j.status.value, "progress": j.progress, "step": j.step,
            "stage": j.stage or 0, "stages": stages, "error": j.error, "result": j.result or {},
            "creative_id": j.creative_id, "project_id": j.project_id, "created_at": _iso(j.created_at),
            "finished_at": _iso(j.finished_at), "params": {k: v for k, v in (j.params or {}).items()
                                                            if k in ("action", "analysis_id", "force")}}


@router.get("/productions/{project_id}")
def get_production(project_id: str):
    with session_scope() as db:
        p = db.get(Project, project_id)
        if p is None:
            raise HTTPException(404, "produção não encontrada")
        voices = _voice_names(db)
        jobs = list(db.scalars(select(Job).where(Job.project_id == p.id).order_by(Job.created_at.desc())))
        creatives = sorted(p.creatives, key=lambda c: c.created_at, reverse=True)
        an = p.analysis or {}
        return {"id": p.id, "name": p.name, "settings": p.settings, "created_at": _iso(p.created_at),
                "analysis": {k: an.get(k) for k in ("mesmo_produto", "relacao", "produto", "o_que_acontece",
                                                    "caracteristicas", "beneficios", "estrategia",
                                                    "sequencia_sugerida", "cenas_repetidas")} if an else None,
                "videos": [asset_view(a) for a in production_assets(db, p)],
                "creatives": [creative_view(db, c, p, voices) for c in creatives],
                "jobs": [job_view(j) for j in jobs[:10]]}


class ReviseIn(BaseModel):
    action: str
    instruction: str = ""
    overrides: dict = Field(default_factory=dict)


@router.post("/creatives/{creative_id}/revise")
def revise_creative(creative_id: str, body: ReviseIn):
    try:
        return {"job_id": revise(creative_id, body.action, body.instruction, body.overrides)}
    except StudioError as e:
        raise HTTPException(422, str(e))


@router.get("/creatives/{creative_id}")
def get_creative(creative_id: str):
    with session_scope() as db:
        c = db.get(Creative, creative_id)
        if c is None:
            raise HTTPException(404, "criativo não encontrado")
        return creative_view(db, c)


@router.delete("/creatives/{creative_id}")
def delete_creative(creative_id: str):
    with session_scope() as db:
        c = db.get(Creative, creative_id)
        if c is None:
            return {"ok": True}
        for child in db.scalars(select(Creative).where(Creative.parent_id == c.id)):
            child.parent_id = c.parent_id
        for j in db.scalars(select(Job).where(Job.creative_id == c.id)):
            j.creative_id = None
        db.delete(c)
    get_storage().delete_prefix(f"creatives/{creative_id}")
    return {"ok": True}


# ---------- tarefas ----------

@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    with session_scope() as db:
        j = db.get(Job, job_id)
        if j is None:
            raise HTTPException(404, "tarefa não encontrada")
        return job_view(j)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str):
    try:
        request_cancel(job_id)
    except KeyError:
        raise HTTPException(404, "tarefa não encontrada")
    return get_job(job_id)


# ---------- galeria e painel ----------

@router.get("/gallery")
def gallery(q: str = "", limit: int = 200):
    with session_scope() as db:
        voices = _voice_names(db)
        out = []
        rows = db.scalars(select(Creative).where(Creative.output_key.is_not(None))
                          .order_by(Creative.created_at.desc()).limit(min(limit, 500)))
        projects: dict[str, Project] = {}
        for c in rows:
            p = projects.get(c.project_id) or db.get(Project, c.project_id)
            projects[c.project_id] = p
            v = creative_view(db, c, p, voices)
            if q and q.lower() not in (v["product"] + " " + v["title"]).lower():
                continue
            v["originals"] = [asset_view(a) for a in production_assets(db, p)]
            out.append(v)
        return out


@router.get("/dashboard")
def dashboard():
    with session_scope() as db:
        produced = db.scalar(select(func.count()).select_from(Creative).where(Creative.output_key.is_not(None))) or 0
        active = list(db.scalars(select(Job).where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
                                 .order_by(Job.created_at.desc())))
        # análise concluída = tem relatório (o JSON vazio é o padrão)
        analyses = sum(1 for a in db.scalars(select(AdAnalysis)) if a.report)
        voices = _voice_names(db)
        recent = []
        for c in db.scalars(select(Creative).where(Creative.output_key.is_not(None))
                            .order_by(Creative.created_at.desc()).limit(6)):
            recent.append(creative_view(db, c, None, voices))
        processing = [job_view(j) for j in active if j.kind in ("studio", "produce", "generate")]
        names = {}
        for j in processing:
            if j["project_id"] and j["project_id"] not in names:
                p = db.get(Project, j["project_id"])
                names[j["project_id"]] = p.name if p else ""
            j["name"] = names.get(j["project_id"], "")
        return {"total": produced + len(processing), "processing": len(processing), "finished": produced,
                "analyses": analyses, "recent": recent, "jobs": processing,
                "analysis_jobs": [job_view(j) for j in active if j.kind == "analysis"]}


# ---------- análise de criativos ----------

def analysis_view(db, a: AdAnalysis, full: bool = False) -> dict:
    job = db.get(Job, a.job_id) if a.job_id else None
    out = {"id": a.id, "name": a.name, "notes": a.notes, "created_at": _iso(a.created_at),
           "video_url": _url(a.video_key), "video_filename": a.video_filename, "duration": a.duration,
           "metrics_urls": [_url(k) for k in a.metrics_keys or []], "job": job_view(job),
           "nota_geral": (a.report or {}).get("nota_geral"),
           "diagnostico": (a.report or {}).get("diagnostico_geral", "")}
    if full:
        out["metrics"] = a.metrics or {}
        out["report"] = a.report or {}
    return out


@router.post("/analyses")
def new_analysis(video: UploadFile = File(...), metrics: list[UploadFile] = File(...),
                 name: str = Form(""), notes: str = Form("")):
    if len(metrics) > 6:
        raise HTTPException(422, "envie no máximo 6 prints")
    with tempfile.TemporaryDirectory() as tmp:
        v = _save(video, Path(tmp) / "video")
        imgs = []
        for k, m in enumerate(metrics):
            p = _save(m, Path(tmp) / f"print{k}")
            imgs.append((p, m.filename or p.name))
        try:
            analysis_id, job_id = create_analysis(v, video.filename or v.name, imgs, name, notes)
        except (ValueError, MediaError) as e:
            raise HTTPException(422, str(e))
    return {"analysis_id": analysis_id, "job_id": job_id}


@router.get("/analyses")
def list_analyses():
    with session_scope() as db:
        return [analysis_view(db, a) for a in db.scalars(select(AdAnalysis).order_by(AdAnalysis.created_at.desc()))]


@router.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: str):
    with session_scope() as db:
        a = db.get(AdAnalysis, analysis_id)
        if a is None:
            raise HTTPException(404, "análise não encontrada")
        return analysis_view(db, a, full=True)


@router.delete("/analyses/{analysis_id}")
def delete_analysis(analysis_id: str):
    with session_scope() as db:
        a = db.get(AdAnalysis, analysis_id)
        if a is None:
            return {"ok": True}
        db.delete(a)
    get_storage().delete_prefix(f"analyses/{analysis_id}")
    return {"ok": True}


# ---------- vozes ----------

def voice_view(v: Voice) -> dict:
    st = get_storage()
    original = next((k for k in (f"voices/{v.id}/original.mp3", f"voices/{v.id}/original.wav",
                                 f"voices/{v.id}/original.m4a", f"voices/{v.id}/original.ogg")
                     if v.reference_audio_key and st.exists(k)), None)
    return {"id": v.id, "name": v.name, "provider": v.provider, "provider_voice_id": v.provider_voice_id,
            "type": "clonada" if v.provider == "chatterbox" else "pronta", "gender": v.gender,
            "tags": v.tags or [], "description": v.description or "", "is_default": bool(v.is_default),
            "sample_url": _url(v.sample_key), "reference_url": _url(original),
            "consent_holder": v.consent_holder, "consent_note": v.consent_note,
            "consent_declared_by": v.consent_declared_by, "consent_at": _iso(v.consent_at),
            "params": v.default_params or {}, "created_at": _iso(v.created_at)}


@router.get("/voices")
def voices_list():
    with session_scope() as db:
        rows = db.scalars(select(Voice).where(Voice.active.is_(True)).order_by(Voice.created_at))
        return [voice_view(v) for v in rows]


@router.get("/voices/presets")
def voice_presets():
    from ..voices import KOKORO_PRESETS

    return KOKORO_PRESETS


@router.post("/voices")
def voice_create(
    name: str = Form(...),
    kind: str = Form("clonada"),                # clonada | pronta
    provider_voice_id: str = Form(""),
    gender: str = Form(""),
    tags: str = Form(""),
    description: str = Form(""),
    reference_audio: UploadFile | None = File(None),
    consent_holder: str = Form(""),
    consent_declared_by: str = Form(""),
    consent_note: str = Form(""),
    consent_proof: UploadFile | None = File(None),
):
    from ..voices import VoiceError, add_cloned_voice

    tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()][:12]
    with tempfile.TemporaryDirectory() as tmp, session_scope() as db:
        if kind == "clonada":
            if reference_audio is None:
                raise HTTPException(422, "envie o áudio de referência (MP3 ou WAV, de 5 a 20 segundos de fala)")
            ref = _save(reference_audio, Path(tmp) / "ref")
            proof = _save(consent_proof, Path(tmp) / "consentimento") if consent_proof is not None else None
            try:
                v = add_cloned_voice(db, name=name, reference=ref, consent_holder=consent_holder,
                                     declared_by=consent_declared_by, consent_note=consent_note,
                                     consent_proof=proof, gender=gender)
            except (VoiceError, MediaError) as e:
                raise HTTPException(422, str(e))
        else:
            if not provider_voice_id:
                raise HTTPException(422, "escolha uma das vozes prontas")
            v = Voice(name=name, provider="kokoro", provider_voice_id=provider_voice_id, gender=gender)
            db.add(v)
            db.flush()
        v.tags, v.description = tag_list, description.strip()
        return voice_view(v)


class VoicePatch(BaseModel):
    name: str | None = None
    tags: list[str] | None = None
    description: str | None = None
    gender: str | None = None
    params: dict | None = None


@router.patch("/voices/{voice_id}")
def voice_update(voice_id: str, body: VoicePatch):
    with session_scope() as db:
        v = db.get(Voice, voice_id)
        if v is None or not v.active:
            raise HTTPException(404, "voz não encontrada")
        if body.name is not None and body.name.strip():
            v.name = body.name.strip()[:100]
        if body.tags is not None:
            v.tags = [t.strip().lower() for t in body.tags if t.strip()][:12]
        if body.description is not None:
            v.description = body.description.strip()
        if body.gender is not None:
            v.gender = body.gender
        if body.params is not None:
            from ..voice.base import VoiceParams

            p = VoiceParams.from_dict(body.params)
            v.default_params = {"speed": p.speed, "energy": p.energy, "emotion": p.emotion,
                                 "pause_scale": p.pause_scale, "intensity": p.intensity}
            v.sample_key = None
        return voice_view(v)


@router.post("/voices/{voice_id}/default")
def voice_default(voice_id: str):
    from ..voices import VoiceError, set_default

    with session_scope() as db:
        v = db.get(Voice, voice_id)
        if v is None:
            raise HTTPException(404, "voz não encontrada")
        try:
            set_default(db, v)
        except VoiceError as e:
            raise HTTPException(422, str(e))
        return voice_view(v)


@router.post("/voices/{voice_id}/sample")
def voice_sample(voice_id: str):
    from ..pipeline import ProductionError
    from ..voices import VoiceError, generate_sample

    try:
        key = generate_sample(voice_id)
    except (VoiceError, ProductionError) as e:
        raise HTTPException(422, str(e))
    except ModuleNotFoundError as e:
        raise HTTPException(503, f"o motor desta voz não está instalado ({e.name}); veja Painel > Status da instalação")
    return {"sample_url": _url(key)}


@router.post("/voices/{voice_id}/reference")
def voice_replace(voice_id: str, reference_audio: UploadFile = File(...), consent_note: str = Form(""),
                  consent_declared_by: str = Form("")):
    from ..voices import VoiceError, replace_reference

    with tempfile.TemporaryDirectory() as tmp, session_scope() as db:
        v = db.get(Voice, voice_id)
        if v is None or not v.active:
            raise HTTPException(404, "voz não encontrada")
        ref = _save(reference_audio, Path(tmp))
        try:
            replace_reference(db, v, ref, consent_note, consent_declared_by)
        except (VoiceError, MediaError) as e:
            raise HTTPException(422, str(e))
        return voice_view(v)


@router.delete("/voices/{voice_id}")
def voice_delete(voice_id: str):
    """Exclui da biblioteca (desativa: os criativos antigos continuam registrados com a voz que usaram)."""
    with session_scope() as db:
        v = db.get(Voice, voice_id)
        if v is None:
            return {"ok": True}
        v.active = False
        was_default = bool(v.is_default)
        v.is_default = False
        if was_default:
            nxt = db.scalars(select(Voice).where(Voice.active.is_(True), Voice.id != v.id)
                             .order_by(Voice.created_at)).first()
            if nxt is not None:
                nxt.is_default = True
    return {"ok": True}


# ---------- status da instalação ----------

def _has(module: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


@router.get("/status")
def status():
    provider = os.environ.get("CRIATIVO_LLM_PROVIDER", "gemini")
    items = []
    if provider == "gemini":
        ok = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        items.append({"name": "Inteligência artificial (Gemini, plano gratuito)", "ok": ok, "required": True,
                      "fix": "Crie a chave grátis em aistudio.google.com/apikey e coloque em GEMINI_API_KEY no "
                             "arquivo .env. Depois reinicie o site."})
    else:
        items.append({"name": f"Inteligência artificial ({provider})", "ok": True, "required": True, "fix": ""})
    items.append({"name": "Editor de vídeo (ffmpeg)", "ok": bool(shutil.which("ffmpeg")), "required": True,
                  "fix": "Instale o ffmpeg e deixe-o no PATH."})
    kokoro = _has("kokoro")
    items.append({"name": "Voz pronta (Kokoro)", "ok": kokoro, "required": True,
                  "fix": "pip install -e \".[kokoro]\" (precisa do Python 3.11 ou 3.12 e do espeak-ng)."})
    items.append({"name": "Voz clonada por áudio de referência (Chatterbox)", "ok": _has("chatterbox"),
                  "required": False,
                  "fix": "Opcional. pip install -e \".[chatterbox]\". Funciona em CPU, mas fica bem mais rápido com placa de vídeo."})
    from ..runner import mode

    items.append({"name": "Processamento em segundo plano", "ok": True, "required": True,
                  "fix": "", "detail": {"thread": "no próprio servidor", "celery": "fila Celery/Redis",
                                        "eager": "na hora (modo de teste)"}.get(mode(), mode())})
    return {"items": items, "ready": all(i["ok"] for i in items if i["required"])}
