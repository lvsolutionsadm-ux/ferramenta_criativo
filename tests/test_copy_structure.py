from types import SimpleNamespace

from criativo.intel.copywriter import Draft, VideoContext, structure_issues

SCENES = [
    {"start": 0, "end": 4, "description": "caminha falando", "tags": ["gancho", "fala"]},
    {"start": 4, "end": 8, "description": "dobra a barra", "tags": ["demonstracao"]},
    {"start": 8, "end": 12, "description": "painel", "tags": ["beneficio"]},
    {"start": 12, "end": 16, "description": "caminha falando", "tags": ["cta", "fala"]},
]


def _draft(lines):
    return Draft(titulo="", angulo="a", tipo_gancho="problema_solucao", estrategia="e", falas=[
        {"texto": t, "papel": p, "video": "V1", "cena": c, "selo": s, "destaque": "", "fatos": []}
        for t, p, c, s in lines])


def _videos():
    return [VideoContext("V1", SimpleNamespace(scenes=SCENES, analysis={}, duration=16.0))]


def test_ordem_e_cenas_validas_passam():
    d = _draft([("Sem tempo?", "hook", 0, ""), ("Dobra fácil.", "demo", 1, ""), ("Painel completo.", "benefit", 2, ""),
                ("Veja mais.", "cta", 3, "")])
    assert structure_issues(d, _videos(), has_offer_condition=False, min_words=0) == []


def test_reprova_cena_fora_de_ordem_fala_na_demo_e_condicao_inventada():
    d = _draft([("Painel completo.", "benefit", 2, ""), ("Dobra fácil.", "demo", 1, ""),
                ("Caminhe.", "benefit", 3, ""), ("Garanta.", "cta", 3, "⚡ Condição exclusiva")])
    msgs = [i.where + ": " + i.message for i in structure_issues(d, _videos(), has_offer_condition=False, min_words=0)]
    assert any(m.startswith("line 2") and "ordem" in m for m in msgs)
    assert any(m.startswith("line 3") and "falando" in m for m in msgs)
    assert any(m.startswith("line 4") and "condição" in m for m in msgs)
    assert len(msgs) == 3


def test_reprova_roteiro_curto_e_selo_longo():
    d = _draft([("Sem tempo?", "hook", 0, "📊 Métricas em tempo real"), ("Dobra fácil.", "demo", 1, "")])
    msgs = [i.where + ": " + i.message for i in structure_issues(d, _videos(), has_offer_condition=False)]
    assert any(m.startswith("script") and "palavras" in m for m in msgs)
    assert any(m.startswith("line 1") and "selo" in m for m in msgs)
