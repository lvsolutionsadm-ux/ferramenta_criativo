import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(not shutil.which("espeak-ng"), reason="espeak-ng necessário para o teste")


@pytest.fixture()
def client(env):
    from criativo.api.app import app

    with TestClient(app) as c:
        yield c


def _setup(client, sample_video):
    prod = client.post("/products", json={
        "name": "Esteira dobrável", "category": "fitness",
        "facts": [{"text": "Dobrável", "source": "fornecedor"}, {"text": "Painel com tempo, velocidade e calorias"}],
    }).json()
    client.put(f"/products/{prod['id']}/offer", json={"show_price": False})
    with open(sample_video, "rb") as f:
        r = client.post("/assets/upload", files={"file": ("esteira.mp4", f, "video/mp4")},
                        data={"origin": "user_upload", "product_id": prod["id"], "authorized_by": "Leonardo"})
    assert r.status_code == 200, r.text
    assert r.json()["authorization_status"] == "authorized"
    voice = client.post("/voices", data={"name": "Teste", "provider": "espeak-test"}).json()
    proj = client.post("/projects", json={"product_id": prod["id"], "name": "Esteira",
                                          "settings": {"voice_id": voice["id"], "edit_style": "dinamico", "max_sources": 1}}).json()
    return prod, proj


SCRIPT = {
    "angle": "praticidade", "mode": "white",
    "title": "Cabe em qualquer canto",
    "badge": "Condição exclusiva no Saiba Mais",
    "lines": [
        {"text": "Sem tempo pra ir pra academia?", "role": "hook"},
        {"text": "Essa esteira dobrável resolve isso dentro de casa.", "role": "benefit", "highlight": ["dobrável"], "fact_refs": [0]},
        {"text": "Terminou? Dobra e guarda.", "role": "demo"},
        {"text": "Confira a condição exclusiva clicando em Saiba Mais.", "role": "cta"},
    ],
}


def test_producao_ponta_a_ponta(client, sample_video, env):
    _, proj = _setup(client, sample_video)
    c = client.post(f"/projects/{proj['id']}/creatives", json={"script": SCRIPT}).json()
    assert client.post(f"/creatives/{c['id']}/check").json() == []

    job = client.post(f"/creatives/{c['id']}/produce").json()
    assert job["status"] == "succeeded", job["error"]

    out = client.get(f"/creatives/{c['id']}").json()
    assert out["video_url"] and out["edit_spec"]["segments"]
    video = env / "storage" / out["output_key"]
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                                      "-show_format", str(video)], capture_output=True, text=True).stdout)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    assert abs(float(info["format"]["duration"]) - out["edit_spec"]["duration"]) < 0.3
    # nova versão herda tudo e muda só o título
    v2 = client.post(f"/creatives/{c['id']}/versions", json={"title": "Treine sem sair de casa"}).json()
    assert v2["version"] == 2 and v2["script"]["lines"] == c["script"]["lines"]
    assert v2["script"]["title"] == "Treine sem sair de casa"


def test_copy_com_escassez_inventada_falha_com_erro_claro(client, sample_video):
    _, proj = _setup(client, sample_video)
    bad = {**SCRIPT, "lines": SCRIPT["lines"][:-1] + [{"text": "Garanta antes que o estoque acabe.", "role": "cta"}]}
    c = client.post(f"/projects/{proj['id']}/creatives", json={"script": bad}).json()
    job = client.post(f"/creatives/{c['id']}/produce").json()
    assert job["status"] == "failed"
    assert "escassez" in job["error"]


def test_material_sem_autorizacao_nao_entra(client, sample_video):
    prod, proj = _setup(client, sample_video)
    with open(sample_video, "rb") as f:
        pend = client.post("/assets/upload", files={"file": ("forn.mp4", f, "video/mp4")},
                           data={"origin": "supplier", "product_id": prod["id"]}).json()
    assert pend["authorization_status"] == "pending"
    c = client.post(f"/projects/{proj['id']}/creatives",
                    json={"script": SCRIPT, "settings": {"asset_ids": [pend["id"]]}}).json()
    job = client.post(f"/creatives/{c['id']}/produce").json()
    assert job["status"] == "failed" and "autorização" in job["error"]


def test_cancelar_tarefa_na_fila(env):
    from criativo.db import session_scope
    from criativo.jobs import request_cancel
    from criativo.models import Creative, Job, Product, Project

    with session_scope() as db:
        p = Product(name="x"); db.add(p); db.flush()
        pr = Project(product_id=p.id, name="x"); db.add(pr); db.flush()
        c = Creative(project_id=pr.id, script=SCRIPT); db.add(c); db.flush()
        j = Job(creative_id=c.id); db.add(j); db.flush()
        jid = j.id
    assert request_cancel(jid).status.value == "cancelled"
