import shutil

import pytest
from fastapi.testclient import TestClient

from criativo.intel.copywriter import Draft
from criativo.intel.llm import set_llm
from criativo.intel.product_analysis import ProductAnalysis
from criativo.intel.variations import Plan
from criativo.intel.video_analysis import VideoAnalysis

pytestmark = pytest.mark.skipif(not shutil.which("espeak-ng"), reason="espeak-ng necessário")


class FakeLLM:
    """Responde como o modelo responderia, para testar o fluxo sem chamar a API."""

    def __init__(self):
        self.calls = []
        self.drafts = 0

    def structured(self, system, content, schema, effort="high"):
        text = "\n".join(c.get("text", "") for c in content if c["type"] == "text")
        self.calls.append((schema.__name__, text))
        if schema is ProductAnalysis:
            return ProductAnalysis(
                o_que_e="esteira dobrável", problema_que_resolve="falta de tempo", beneficio_principal="caminhar em casa",
                por_que_comprar="praticidade", publico="quem trabalha muito", diferencial="dobra",
                melhor_argumento="treine sem sair de casa", como_demonstrar=["dobrando"], ganchos=["Sem tempo?"],
                chamadas=["Saiba mais"], caracteristicas_beneficios=[], angulos=["praticidade", "espaço"],
                cuidados=["não falar de emagrecimento"])
        if schema is VideoAnalysis:
            return VideoAnalysis(produto_identificado="esteira", resumo="demonstração", sequencia="liga, usa, dobra",
                                 problemas=[], cenas=[
                {"start": 0, "end": 6, "acao": "caminha", "descricao": "pessoa caminhando", "mostra_produto": True,
                 "qualidade": 5, "texto_na_tela": False, "pessoa_falando": False, "usos": ["gancho"], "posicao_produto": "baixo"},
                {"start": 6, "end": 12, "acao": "dobra", "descricao": "dobrando a esteira", "mostra_produto": True,
                 "qualidade": 4, "texto_na_tela": False, "pessoa_falando": False, "usos": ["demonstracao"], "posicao_produto": "meio"},
                {"start": 12, "end": 18, "acao": "guarda", "descricao": "esteira encostada", "mostra_produto": True,
                 "qualidade": 4, "texto_na_tela": False, "pessoa_falando": False, "usos": ["cta"], "posicao_produto": "meio"}])
        if schema is Plan:
            return Plan(estrategias=[
                {"angulo": "falta de tempo", "tipo_gancho": "problema_solucao", "ideia_de_gancho": "Sem tempo?", "video": "V1", "por_que": "dor"},
                {"angulo": "economia de espaço", "tipo_gancho": "curiosidade", "ideia_de_gancho": "Cabe no quarto", "video": "V1", "por_que": "objeção"}])
        if schema is Draft:
            self.drafts += 1
            hook = "Sem tempo pra academia?" if "Ângulo deste criativo: falta de tempo" in text else "Mora em apartamento pequeno?"
            # o primeiro rascunho inventa escassez, para testar a correção automática
            cta = "Garanta antes que o estoque acabe." if self.drafts == 1 else "Confira clicando em Saiba Mais."
            return Draft(titulo="Treine sem sair de casa", angulo="x", tipo_gancho="problema_solucao", estrategia="y", falas=[
                {"texto": hook, "papel": "hook", "video": "V1", "cena": 0, "selo": "⏰ Sem tempo?", "elemento": None, "destaque": "", "fatos": []},
                {"texto": "Ela dobra e fica fininha.", "papel": "demo", "video": "V1", "cena": 1, "selo": "",
                 "elemento": {"kind": "check", "text": "dobrável"}, "destaque": "dobra", "fatos": [0]},
                {"texto": cta, "papel": "cta", "video": "V1", "cena": 2, "selo": "👇 Confira",
                 "elemento": {"kind": "button", "text": "Saiba mais"}, "destaque": "", "fatos": []}])
        raise AssertionError(schema)


@pytest.fixture()
def client(env, monkeypatch):
    from criativo.api.app import app
    from criativo.intel import copywriter

    monkeypatch.setattr(copywriter, "MIN_WORDS", 0)  # o roteiro falso é curto de propósito

    fake = FakeLLM()
    set_llm(fake)
    with TestClient(app) as c:
        c.fake = fake
        yield c
    set_llm(None)


def test_gera_criativos_diferentes_a_partir_das_cenas(client, sample_video):
    prod = client.post("/products", json={"name": "Esteira", "facts": [{"text": "Dobrável"}]}).json()
    client.put(f"/products/{prod['id']}/offer",
               json={"show_price": True, "promo_price": 89.9, "original_price": 129.9, "discount_pct": 30})
    with open(sample_video, "rb") as f:
        asset = client.post("/assets/upload", files={"file": ("e.mp4", f, "video/mp4")},
                            data={"origin": "user_upload", "product_id": prod["id"], "authorized_by": "Leo"}).json()
    voice = client.post("/voices", data={"name": "T", "provider": "espeak-test"}).json()
    voice2 = client.post("/voices", data={"name": "T2", "provider": "espeak-test"}).json()
    proj = client.post("/projects", json={"product_id": prod["id"], "name": "P",
                                          "settings": {"voice_ids": [voice["id"], voice2["id"]]}}).json()

    job = client.post(f"/projects/{proj['id']}/generate", json={"layouts": ["legenda", "oferta"], "mode": "moderado"}).json()
    assert job["status"] == "succeeded", job["error"]
    ids = job["result"]["creative_ids"]
    assert len(ids) == 2
    creatives = [client.get(f"/creatives/{i}").json() for i in ids]
    hooks = {c["script"]["lines"][0]["text"] for c in creatives}
    assert len(hooks) == 2                                   # estratégias diferentes
    for c in creatives:
        assert "estoque" not in " ".join(l["text"] for l in c["script"]["lines"])  # escassez corrigida
        assert c["script"]["lines"][1]["source_in"] == 6     # fala ligada à cena de dobrar
        assert c["video_url"]                                 # vídeo produzido
    assert creatives[0]["settings"]["layout"] == "legenda" and creatives[0]["script"]["badge"] == ""
    assert creatives[0]["script"]["title"] == "Treine sem sair de casa"
    assert creatives[1]["settings"]["layout"] == "oferta" and creatives[1]["script"]["badge"] == "30% de desconto"
    assert all(l["tag"] == "" for c in creatives for l in c["script"]["lines"])
    assert [c["settings"]["voice_id"] for c in creatives] == [voice["id"], voice2["id"]]  # uma voz por vídeo
    # a análise do produto e do vídeo foi salva e reaproveitada
    assert sum(1 for n, _ in client.fake.calls if n == "VideoAnalysis") == 1
    assert client.get(f"/products/{prod['id']}").json()["analysis"]["o_que_e"] == "esteira dobrável"
