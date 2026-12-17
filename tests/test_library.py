import pytest

from criativo import library
from criativo.db import session_scope
from criativo.models import AssetOrigin, AuthorizationStatus


def test_upload_proprio_autorizado(env, sample_video):
    with session_scope() as db:
        a = library.import_file(db, sample_video, "esteira.mp4", AssetOrigin.USER_UPLOAD, authorized_by="Leonardo")
        assert a.authorization_status == AuthorizationStatus.AUTHORIZED
        assert len(a.scenes) == 3
        library.assert_usable(a)


def test_fornecedor_sem_licenca_fica_pendente(env, sample_video):
    with session_scope() as db:
        a = library.import_file(db, sample_video, "f.mp4", AssetOrigin.SUPPLIER, authorized_by="x", detect=False)
        assert a.authorization_status == AuthorizationStatus.PENDING
        with pytest.raises(library.AuthorizationError):
            library.assert_usable(a)
        library.authorize(db, a, "Leonardo", "e-mail do fornecedor liberando uso", "cessão do fornecedor")
        library.assert_usable(a)


def test_video_de_tiktok_so_como_referencia(env, sample_video):
    with session_scope() as db:
        with pytest.raises(library.AuthorizationError):
            library.import_file(db, sample_video, "t.mp4", AssetOrigin.SUPPLIER,
                                source_url="https://www.tiktok.com/@x/video/1", detect=False)
        ref = library.register_reference(db, "https://www.tiktok.com/@x/video/1", "gancho bom")
        with pytest.raises(library.AuthorizationError):
            library.authorize(db, ref, "Leonardo", "quero usar")
        with pytest.raises(library.AuthorizationError):
            library.assert_usable(ref)
