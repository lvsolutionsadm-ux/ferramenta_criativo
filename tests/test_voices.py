import subprocess

import pytest
from fastapi.testclient import TestClient

from criativo.voices import assign_voices


def test_alternar_vozes():
    assert assign_voices(["a", "b"], 5) == ["a", "b", "a", "b", "a"]
    assert assign_voices([], 3) == []


def test_sortear_usa_todas_sem_repetir_em_seguida():
    for seed in range(30):
        out = assign_voices(["a", "b", "c"], 9, "sortear", seed=seed)
        assert all(out[i] != out[i + 1] for i in range(8))
        assert sorted(out[:3]) == ["a", "b", "c"]


@pytest.fixture()
def mp3(tmp_path):
    p = tmp_path / "voz.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=8",
                    "-c:a", "libmp3lame", str(p)], check=True)
    return p


def test_upload_de_voz_exige_consentimento(env, mp3):
    from criativo.api.app import app

    with TestClient(app) as c:
        with open(mp3, "rb") as f:
            r = c.post("/voices", data={"name": "Ana"}, files={"reference_audio": ("voz.mp3", f, "audio/mpeg")})
        assert r.status_code == 422
        assert c.get("/voices").json() == []

        with open(mp3, "rb") as f:
            r = c.post("/voices", data={"name": "Ana", "consent_holder": "Ana Souza", "consent_declared_by": "Leo",
                                        "consent_note": "autorizou uso da voz em anúncios"},
                       files={"reference_audio": ("voz.mp3", f, "audio/mpeg")})
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["provider"] == "chatterbox" and v["reference_audio_key"].endswith("referencia.wav")
        assert v["consent_at"] and v["consent_holder"] == "Ana Souza"
        assert [x["id"] for x in c.get("/voices").json()] == [v["id"]]
        c.delete(f"/voices/{v['id']}")
        assert c.get("/voices").json() == []


def test_audio_curto_e_recusado(env, tmp_path):
    from criativo.api.app import app

    p = tmp_path / "curto.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=2", str(p)], check=True)
    with TestClient(app) as c, open(p, "rb") as f:
        r = c.post("/voices", data={"name": "X", "consent_holder": "X", "consent_declared_by": "Leo",
                                    "consent_note": "ok"}, files={"reference_audio": ("c.mp3", f, "audio/mpeg")})
        assert r.status_code == 422
        assert c.get("/voices").json() == []
