"""Biblioteca de materiais com controle de origem e autorização de uso.

Nenhum material entra num render sem autorização registrada. Vídeos de terceiros
(TikTok, YouTube, Kwai...) só podem ser registrados como referência de ideia.
"""
from __future__ import annotations

import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .media.ffmpeg import probe
from .media.scenes import detect_scenes
from .models import Asset, AssetOrigin, AuthorizationStatus
from .storage import get_storage

THIRD_PARTY_PLATFORMS = ("tiktok.com", "youtube.com", "youtu.be", "kwai.com", "instagram.com", "facebook.com")


class AuthorizationError(Exception):
    pass


def _is_third_party_url(url: str) -> bool:
    u = url.lower()
    return any(p in u for p in THIRD_PARTY_PLATFORMS)


def register_reference(db: Session, url: str, note: str = "", product_id: str | None = None) -> Asset:
    """Registra um vídeo de terceiros apenas como referência (não é baixado nem usado no render)."""
    asset = Asset(
        product_id=product_id, kind="video", source_url=url, filename=url,
        origin=AssetOrigin.REFERENCE_ONLY, authorization_status=AuthorizationStatus.REFERENCE_ONLY,
        authorization_note=note,
    )
    db.add(asset)
    db.flush()
    return asset


def import_file(
    db: Session,
    src: Path,
    filename: str,
    origin: AssetOrigin,
    *,
    product_id: str | None = None,
    license_type: str = "",
    authorization_note: str = "",
    authorized_by: str = "",
    source_url: str = "",
    proof_file: Path | None = None,
    expires_at: datetime | None = None,
    detect: bool = True,
) -> Asset:
    if origin == AssetOrigin.REFERENCE_ONLY:
        raise AuthorizationError("material de referência não é importado; use register_reference")
    if source_url and _is_third_party_url(source_url) and origin not in (AssetOrigin.USER_UPLOAD, AssetOrigin.OWN_PRODUCTION):
        raise AuthorizationError(
            "vídeos de plataformas de terceiros só entram como referência, a não ser que sejam do próprio usuário"
        )

    info = probe(src)
    kind = "video" if info["width"] else "audio"
    asset = Asset(
        product_id=product_id, kind=kind, filename=filename, source_url=source_url,
        duration=info["duration"], width=info["width"], height=info["height"], has_audio=info["has_audio"],
        origin=origin, license_type=license_type, authorization_note=authorization_note,
        authorized_by=authorized_by, authorization_expires_at=expires_at,
    )
    db.add(asset)
    db.flush()

    storage = get_storage()
    ext = Path(filename).suffix.lower() or ".mp4"
    asset.storage_key = storage.put_file(src, f"assets/{asset.id}/original{ext}")
    if proof_file is not None:
        asset.authorization_proof_key = storage.put_file(proof_file, f"assets/{asset.id}/autorizacao{proof_file.suffix}")

    asset.authorization_status = _initial_status(asset)
    if asset.authorization_status == AuthorizationStatus.AUTHORIZED:
        asset.authorized_at = datetime.now(timezone.utc)

    if detect and kind == "video":
        asset.scenes = detect_scenes(src)
    return asset


def _initial_status(asset: Asset) -> AuthorizationStatus:
    # Material próprio com declaração de quem autoriza é liberado na hora.
    if asset.origin in (AssetOrigin.USER_UPLOAD, AssetOrigin.OWN_PRODUCTION) and asset.authorized_by:
        return AuthorizationStatus.AUTHORIZED
    # Fornecedor e banco licenciado precisam do tipo de licença e de prova ou nota da autorização.
    if asset.origin in (AssetOrigin.SUPPLIER, AssetOrigin.LICENSED_STOCK):
        if asset.license_type and asset.authorized_by and (asset.authorization_proof_key or asset.authorization_note):
            return AuthorizationStatus.AUTHORIZED
    if asset.origin == AssetOrigin.GENERATED:
        return AuthorizationStatus.AUTHORIZED
    return AuthorizationStatus.PENDING


def authorize(db: Session, asset: Asset, authorized_by: str, note: str, license_type: str = "",
              proof_file: Path | None = None, expires_at: datetime | None = None) -> Asset:
    if asset.origin == AssetOrigin.REFERENCE_ONLY:
        raise AuthorizationError("referências de terceiros não podem ser autorizadas para uso no render")
    if not authorized_by or not note:
        raise AuthorizationError("informe quem autoriza e a base da autorização")
    asset.authorized_by = authorized_by
    asset.authorization_note = note
    if license_type:
        asset.license_type = license_type
    if proof_file is not None:
        asset.authorization_proof_key = get_storage().put_file(
            proof_file, f"assets/{asset.id}/autorizacao{proof_file.suffix}"
        )
    asset.authorization_expires_at = expires_at
    asset.authorization_status = AuthorizationStatus.AUTHORIZED
    asset.authorized_at = datetime.now(timezone.utc)
    return asset


def assert_usable(asset: Asset) -> None:
    if asset.authorization_status != AuthorizationStatus.AUTHORIZED:
        raise AuthorizationError(
            f"o material '{asset.filename}' não tem autorização de uso (status: {asset.authorization_status.value})"
        )
    exp = asset.authorization_expires_at
    if exp is not None:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise AuthorizationError(f"a autorização de uso de '{asset.filename}' expirou")
    if not asset.storage_key:
        raise AuthorizationError(f"o material '{asset.filename}' não tem arquivo armazenado")


def fetch_local(asset: Asset, work_dir: Path) -> Path:
    """Copia o arquivo do material para a pasta de trabalho (somente se autorizado)."""
    assert_usable(asset)
    dest = work_dir / f"asset_{asset.id}{Path(asset.storage_key).suffix}"
    if not dest.exists():
        get_storage().get_file(asset.storage_key, dest)
    return dest
