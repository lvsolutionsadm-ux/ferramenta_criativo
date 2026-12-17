"""Modelos persistidos.

Regras importantes codificadas aqui:
- Todo material (Asset) tem origem e status de autorização. Só material AUTHORIZED entra num render.
- Toda voz tem um titular e um registro de consentimento. Sem consentimento a voz não é usada.
- Preço, desconto, frete e escassez só existem se estiverem cadastrados na oferta (Offer).
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # Fatos comprovados: [{"text": "Dobrável", "source": "ficha do fornecedor"}]
    facts: Mapped[list] = mapped_column(JSON, default=list)
    target_audience: Mapped[str] = mapped_column(Text, default="")
    # Resultado da análise de produto (as 10 perguntas, características -> benefícios).
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    offers: Mapped[list["Offer"]] = relationship(back_populates="product", cascade="all, delete-orphan")


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    show_price: Mapped[bool] = mapped_column(Boolean, default=False)
    original_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    promo_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    discount_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_shipping: Mapped[bool] = mapped_column(Boolean, default=False)
    conditions: Mapped[str] = mapped_column(Text, default="")
    # Escassez só pode ser mencionada se for real e documentada.
    limited_stock: Mapped[bool] = mapped_column(Boolean, default=False)
    limited_stock_evidence: Mapped[str] = mapped_column(Text, default="")
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    product: Mapped[Product] = relationship(back_populates="offers")


class AssetOrigin(str, enum.Enum):
    USER_UPLOAD = "user_upload"          # gravado ou enviado pelo próprio usuário
    SUPPLIER = "supplier"                # material cedido pelo fornecedor/fabricante
    LICENSED_STOCK = "licensed_stock"    # banco de vídeos com licença comercial
    OWN_PRODUCTION = "own_production"    # produção própria da empresa
    GENERATED = "generated"              # gerado pela plataforma (ex.: narração)
    REFERENCE_ONLY = "reference_only"    # link/vídeo de terceiros só como referência de ideia


class AuthorizationStatus(str, enum.Enum):
    PENDING = "pending"
    AUTHORIZED = "authorized"
    REJECTED = "rejected"
    REFERENCE_ONLY = "reference_only"


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="video")  # video | audio | image
    filename: Mapped[str] = mapped_column(String(300), default="")
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=False)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    origin: Mapped[AssetOrigin] = mapped_column(Enum(AssetOrigin))
    license_type: Mapped[str] = mapped_column(String(200), default="")
    authorization_status: Mapped[AuthorizationStatus] = mapped_column(
        Enum(AuthorizationStatus), default=AuthorizationStatus.PENDING
    )
    authorization_note: Mapped[str] = mapped_column(Text, default="")
    authorization_proof_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    authorized_by: Mapped[str] = mapped_column(String(200), default="")
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    authorization_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Cenas detectadas: [{"start": 0.0, "end": 3.2, "description": "", "tags": []}]
    scenes: Mapped[list] = mapped_column(JSON, default=list)
    # Resultado da análise visual (modelo/marca visível, texto queimado na imagem, pessoa falando...).
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Voice(Base):
    __tablename__ = "voices"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100))
    provider: Mapped[str] = mapped_column(String(50))  # kokoro | chatterbox | recorded | ...
    provider_voice_id: Mapped[str] = mapped_column(String(200), default="")
    reference_audio_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    gender: Mapped[str] = mapped_column(String(20), default="")
    language: Mapped[str] = mapped_column(String(20), default="pt-BR")
    # Consentimento do titular da voz (obrigatório para vozes clonadas).
    consent_holder: Mapped[str] = mapped_column(String(200), default="")
    consent_proof_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Declaração de quem cadastrou (ex.: "autorização por escrito no WhatsApp em 10/12/2026").
    consent_note: Mapped[str] = mapped_column(Text, default="")
    consent_declared_by: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Parâmetros padrão: {"speed": 1.0, "energy": 0.5, "emotion": "neutral", "pause_scale": 1.0}
    default_params: Mapped[dict] = mapped_column(JSON, default=dict)
    # Características para organizar a biblioteca (ex.: ["feminina", "calma", "jovem"]).
    tags: Mapped[list | None] = mapped_column(JSON, nullable=True, default=list)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    is_default: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)
    # Amostra gerada com a própria voz, para ouvir na biblioteca.
    sample_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    # Configurações vigentes do projeto (modo de copy, voz, estilo de edição, preço...).
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # "studio" = criativo feito no estúdio a partir de dois vídeos enviados.
    kind: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    # Análise conjunta dos vídeos (relação entre eles, produto, cenas, estratégia).
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    creatives: Mapped[list["Creative"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Creative(Base):
    """Uma versão de um criativo. Alterações geram nova linha com parent_id apontando para a anterior."""

    __tablename__ = "creatives"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("creatives.id"), nullable=True)
    slot: Mapped[int] = mapped_column(Integer, default=1)     # "vídeo 2" do projeto
    version: Mapped[int] = mapped_column(Integer, default=1)
    angle: Mapped[str] = mapped_column(String(200), default="")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    script: Mapped[dict] = mapped_column(JSON, default=dict)
    edit_spec: Mapped[dict] = mapped_column(JSON, default=dict)
    output_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    subtitles_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    narration_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    project: Mapped[Project] = relationship(back_populates="creatives")


class JobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    creative_id: Mapped[str | None] = mapped_column(ForeignKey("creatives.id"), nullable=True)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(50), default="produce")  # produce | generate
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[JobStatus] = mapped_column(Enum(JobStatus), default=JobStatus.QUEUED)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    step: Mapped[str] = mapped_column(String(200), default="")
    # Etapa numerada mostrada na interface (1 = analisando vídeos ... 7 = renderizando).
    stage: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker_task_id: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdAnalysis(Base):
    """Análise de um anúncio já publicado: vídeo + prints das métricas -> relatório."""

    __tablename__ = "ad_analyses"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    video_key: Mapped[str] = mapped_column(String(500))
    video_filename: Mapped[str] = mapped_column(String(300), default="")
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    metrics_keys: Mapped[list] = mapped_column(JSON, default=list)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Números lidos dos prints e relatório final.
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
