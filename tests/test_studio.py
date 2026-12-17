"""Estúdio (dois vídeos -> um anúncio), análise de criativo e biblioteca de vozes, com uma IA simulada
só nos testes (a plataforma de verdade usa o Gemini)."""
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from criativo.ad_review import AdReport, MetricsRead
from criativo.intel.combined_analysis import CombinedAnalysis
from criativo.intel.copywriter import Draft, copied_passages
from criativo.intel.llm import set_llm
from criativo.intel.video_analysis import VideoAnalysis
from criativo.studio import StudioError, format_price, parse_price
from criativo.voice.narration import speakable

needs_espeak = pytest.mark.skipif(not shutil.which("espeak-ng"), reason="espeak-ng necessário")

ORIGINAL = "essa esteira é a melhor do mercado e cabe em qualquer lugar"


def _scene(s, e, acao):
    return {"start": s, "end": e, "acao": acao, "descricao": acao, "mostra_produto": True, "qualidade": 5,
            "texto_na_tela": False, "pessoa_falando": False, "usos": ["demonstracao"], "posicao_produto": "meio"}


class FakeLLM:
    def __init__(self, same_product=True):
        self.same = same_product
        self.drafts = 0
        self.calls = []

    def structured(self, system, content, schema, effort="high"):
        text = "\n".join(c.get("text", "") for c in content if c["type"] == "text")
        self.calls.append((schema.__name__, text))
        if schema is VideoAnalysis:
            return VideoAnalysis(produto_identificado="esteira", resumo="demo", sequencia="usa e dobra", problemas=[],
                                 cenas=[_scene(0, 6, "caminha"), _scene(6, 12, "painel"), _scene(12, 18, "dobra")])
        if schema is CombinedAnalysis:
            return CombinedAnalysis(
                mesmo_produto=self.same, relacao="mesma esteira" if self.same else "produtos diferentes", confianca=5,
                produto="esteira dobrável", categoria="fitness", o_que_acontece="uso e dobra",
                caracteristicas=["dobrável", "painel digital"], origem_caracteristicas=["V1 cena 2", "V2 cena 1"],
                beneficios=["economiza espaço"], publico="quem treina em casa", falas_originais=["V1: " + ORIGINAL],
                cenas_repetidas=[], descartar=[{"video": "V2", "cena": 2, "motivo": "repetida"}],
                melhores_ganchos=[{"video": "V1", "cena": 0, "motivo": "movimento"}],
                estrategia="praticidade em casa", sequencia_sugerida="V1 0, V2 1, V1 2")
        if schema is Draft:
            self.drafts += 1
            # o primeiro rascunho copia a narração original e usa uma cena descartada: deve ser corrigido
            first = self.drafts == 1
            return Draft(titulo="Treine em casa", angulo="espaço", tipo_gancho="problema_solucao", estrategia="praticidade", falas=[
                {"texto": ("Essa esteira é a melhor do mercado e cabe em qualquer lugar." if first
                           else "Quer caminhar em casa sem perder espaço na sala?"),
                 "papel": "hook", "video": "V1", "cena": 0, "selo": "x", "elemento": None, "destaque": "", "fatos": []},
                {"texto": "O painel digital mostra o tempo e o ritmo do seu treino.", "papel": "demo",
                 "video": "V2", "cena": 2 if first else 1, "selo": "", "elemento": {"kind": "check", "text": "painel"},
                 "destaque": "painel", "fatos": [1]},
                {"texto": "Depois do treino ela dobra e cabe encostada na parede do quarto.", "papel": "benefit",
                 "video": "V1", "cena": 2, "selo": "", "elemento": None, "destaque": "", "fatos": [0]},
                {"texto": "Leve a sua por R$ 899,90 e comece a treinar ainda nesta semana.", "papel": "cta",
                 "video": "V1", "cena": 2, "selo": "", "elemento": None, "destaque": "", "fatos": []}])
        if schema is MetricsRead:
            return MetricsRead(plataforma="TikTok Ads", observacoes="", metricas=[
                {"nome": "Impressões", "chave": "impressoes", "valor_texto": "10.000", "valor": 10000, "periodo_ou_contexto": ""},
                {"nome": "Cliques", "chave": "cliques", "valor_texto": "80", "valor": 80, "periodo_ou_contexto": ""},
                {"nome": "Gasto", "chave": "investimento", "valor_texto": "R$ 120,00", "valor": 120, "periodo_ou_contexto": ""}])
        if schema is AdReport:
            assert "CTR (calculado): 0,80%" in text
            return AdReport.model_validate({
                "diagnostico_geral": "gancho fraco", "nota_geral": 5, "principal_gargalo": "clique", "transcricao": "",
                "avaliacao_video": [{"criterio": "Força do gancho", "nota": 2, "comentario": "0-3s sem produto"}],
                "pontos_fortes": [], "pontos_fracos": [{"ponto": "abertura lenta", "momento": "0-3s", "por_que": "perde atenção"}],
                "motivos_abandono": ["demora"], "leitura_metricas": [{"metrica": "CTR", "valor": "0,8%", "situacao": "ruim", "explicacao": "baixo"}],
                "analise_metricas": "CTR baixo", "hipoteses": ["testar gancho"], "fatores_fora_do_criativo": ["público"],
                "precisa_de_mais_dados": ["compras"], "mudancas": [{"area": "copy", "o_que_mudar": "gancho", "por_que": "ctr"}],
                "nova_versao": {"gancho": "Cabe na sala?", "titulo": "Esteira compacta", "copy_completa": "...",
                                "sequencia": [{"tempo": "0-3s", "imagem": "dobra", "fala": "Cabe na sala?", "texto_na_tela": ""}],
                                "narracao": "animada", "recomendacoes_edicao": ["produto no 1º segundo"]}})
        raise AssertionError(schema)


def test_preco():
    assert parse_price("R$ 89,90") == 89.9
    assert parse_price("1.299,90") == 1299.9
    assert parse_price("89.90") == 89.9
    assert format_price(1299.9) == "R$ 1.299,90"
    with pytest.raises(StudioError):
        parse_price("barato")


def test_voz_le_preco_por_extenso():
    assert speakable("Por R$ 899,90 hoje") == "Por 899 reais e 90 centavos hoje"
    assert speakable("até 120kg") == "até 120 quilos"


def test_detecta_copia_da_narracao_original():
    assert copied_passages("Olha: essa esteira é a melhor do mercado!", [ORIGINAL])
    assert not copied_passages("Caminhe em casa sem perder espaço", [ORIGINAL])


@pytest.fixture()
def video(tmp_path):
    p = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:d=18:r=30",
                    "-f", "lavfi", "-i", "sine=f=300:d=18", "-shortest", "-c:v", "libx264", "-c:a", "aac",
                    "-pix_fmt", "yuv420p", str(p)], check=True)
    return p


def _upload(c, path, name):
    with open(path, "rb") as f:
        r = c.post("/api/uploads/video", data={"declared": "true"}, files={"file": (name, f, "video/mp4")})
    assert r.status_code == 200, r.text
    return r.json()


@needs_espeak
def test_fluxo_completo_do_estudio(env, video):
    from criativo.api.app import app
    from criativo.db import session_scope
    from criativo.models import Voice

    fake = FakeLLM()
    set_llm(fake)
    try:
        with TestClient(app) as c:
            with open(video, "rb") as f:
                assert c.post("/api/uploads/video", files={"file": ("a.mp4", f, "video/mp4")}).status_code == 422
            a, b = _upload(c, video, "a.mp4"), _upload(c, video, "b.mp4")
            assert a["duration"] > 17 and a["thumb_url"]
            with session_scope() as db:
                db.add(Voice(name="Teste", provider="espeak-test", is_default=True))
            r = c.post("/api/productions", json={"video_ids": [a["id"], b["id"]], "settings": {
                "copy_mode": "agressivo", "price_on": True, "price_text": "899,90", "title_on": True}})
            assert r.status_code == 200, r.text
            job = c.get(f"/api/jobs/{r.json()['job_id']}").json()
            assert job["status"] == "succeeded", job["error"]
            prod = c.get(f"/api/productions/{r.json()['project_id']}").json()
            cr = prod["creatives"][0]
            assert cr["video_url"] and cr["title"] == "Treine em casa" and cr["voice"] == "Teste"
            assert cr["settings"]["price_text"] == "R$ 899,90"
            assert prod["name"] == "esteira dobrável"
            # a cópia da narração original e a cena descartada foram corrigidas na 2ª tentativa
            assert fake.drafts == 2 and "Essa esteira é a melhor" not in " ".join(l["text"] for l in cr["copy"])
            drafts = [t for n, t in fake.calls if n == "Draft"]
            assert "repete a narração" in drafts[1] and "marcada para evitar" in drafts[1]
            assert "AGRESSIVO" in drafts[0] and "R$ 899,90" in drafts[0]

            # alterar só a narração: mesma copy, sem chamar a IA de novo
            n = len(fake.calls)
            r = c.post(f"/api/creatives/{cr['id']}/revise", json={"action": "alterar_narracao", "overrides": {"narration_on": False}})
            j = c.get(f"/api/jobs/{r.json()['job_id']}").json()
            assert j["status"] == "succeeded", j["error"]
            v2 = c.get(f"/api/creatives/{j['creative_id']}").json()
            assert v2["version"] == 2 and v2["voice"] == "sem narração" and len(fake.calls) == n

            g = c.get("/api/gallery").json()
            assert len(g) == 2 and len(g[0]["originals"]) == 2
            d = c.get("/api/dashboard").json()
            assert d["finished"] == 2 and d["processing"] == 0
            assert c.delete(f"/api/creatives/{v2['id']}").json()["ok"]
            assert len(c.get("/api/gallery").json()) == 1
    finally:
        set_llm(None)


def test_videos_sem_relacao_pedem_confirmacao(env, video):
    from criativo.api.app import app

    set_llm(FakeLLM(same_product=False))
    try:
        with TestClient(app) as c:
            a, b = _upload(c, video, "a.mp4"), _upload(c, video, "b.mp4")
            r = c.post("/api/productions", json={"video_ids": [a["id"], b["id"]], "settings": {"narration_on": False}})
            job = c.get(f"/api/jobs/{r.json()['job_id']}").json()
            assert job["status"] == "succeeded" and job["result"]["needs_confirmation"]
            assert job["result"]["reason"] == "produtos diferentes"
            assert c.get(f"/api/productions/{r.json()['project_id']}").json()["creatives"] == []
    finally:
        set_llm(None)


def test_analise_de_criativo(env, video, tmp_path):
    from PIL import Image

    from criativo.api.app import app

    img = tmp_path / "print.png"
    Image.new("RGB", (300, 120), "white").save(img)
    set_llm(FakeLLM())
    try:
        with TestClient(app) as c, open(video, "rb") as fv, open(img, "rb") as fi:
            r = c.post("/api/analyses", data={"name": "Anúncio 1", "notes": "teste"},
                       files=[("video", ("ad.mp4", fv, "video/mp4")), ("metrics", ("print.png", fi, "image/png"))])
            assert r.status_code == 200, r.text
            a = c.get(f"/api/analyses/{r.json()['analysis_id']}").json()
            assert a["job"]["status"] == "succeeded", a["job"]["error"]
            assert a["report"]["nota_geral"] == 5
            calc = {m["chave"]: m["valor"] for m in a["metrics"]["calculadas"]}
            assert calc["ctr"] == 0.8 and calc["cpc"] == 1.5 and calc["cpm"] == 12.0
            assert c.get("/api/dashboard").json()["analyses"] == 1
    finally:
        set_llm(None)


def test_biblioteca_de_vozes(env, monkeypatch):
    monkeypatch.setenv("CRIATIVO_SEED_VOICES", "1")
    from criativo.api.app import app

    with TestClient(app) as c:
        vs = c.get("/api/voices").json()
        assert [v["name"] for v in vs] == ["Dora", "Alex", "Santa"] and vs[0]["is_default"]
        alex = vs[1]["id"]
        assert c.post(f"/api/voices/{alex}/default").json()["is_default"]
        vs = {v["name"]: v for v in c.get("/api/voices").json()}
        assert not vs["Dora"]["is_default"]
        r = c.patch(f"/api/voices/{alex}", json={"tags": ["Grave", " calma "], "params": {"speed": 3}}).json()
        assert r["tags"] == ["grave", "calma"] and r["params"]["speed"] == 1.4
        c.delete(f"/api/voices/{alex}")
        vs = c.get("/api/voices").json()
        assert len(vs) == 2 and vs[0]["is_default"]
