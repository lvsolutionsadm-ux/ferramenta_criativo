from types import SimpleNamespace

from criativo.compliance import check_script, has_errors
from criativo.script import Script

PRODUCT = SimpleNamespace(facts=[{"text": "Dobrável", "source": "fornecedor"}])


def offer(**kw):
    base = dict(show_price=True, promo_price=89.9, original_price=129.9, discount_pct=None, free_shipping=False,
                limited_stock=False, valid_until=None)
    base.update(kw)
    return SimpleNamespace(**base)


def s(*lines, title="", badge=""):
    return Script(title=title, badge=badge, lines=[{"text": t} for t in lines])


def errors(script, off):
    return [i.message for i in check_script(script, PRODUCT, off) if i.level == "error"]


def test_preco_cadastrado_passa():
    assert not has_errors(check_script(s("Por apenas R$ 89,90."), PRODUCT, offer()))


def test_preco_inventado_bloqueia():
    assert any("não confere" in m for m in errors(s("Por apenas R$ 59,90."), offer()))


def test_preco_com_exibicao_desligada_bloqueia():
    assert errors(s("Por apenas R$ 89,90."), offer(show_price=False))


def test_menos_de_cem_confere_com_preco():
    assert not errors(s("Olha o que você compra por menos de R$ 100."), offer())
    assert errors(s("Olha o que você compra por menos de R$ 80."), offer())


def test_escassez_inventada_bloqueia():
    assert errors(s("Garanta a sua antes que o estoque acabe."), offer())
    assert not errors(s("Garanta a sua antes que o estoque acabe."), offer(limited_stock=True))


def test_frete_e_desconto_precisam_estar_cadastrados():
    assert errors(s("Frete grátis pra todo o Brasil."), offer())
    assert errors(s("Com 30% de desconto."), offer())
    assert not errors(s("Com 30% de desconto."), offer(discount_pct=30))


def test_so_hoje_exige_prazo():
    assert errors(s("Só hoje nessa condição."), offer())


def test_fato_inexistente():
    script = Script(lines=[{"text": "Ela é dobrável.", "fact_refs": [3]}])
    assert errors(script, offer())


def test_cta_neutro_passa():
    assert not errors(s("Confira a condição exclusiva clicando em Saiba Mais."), offer(show_price=False))


def test_comparacao_de_preco_com_exibicao_desligada():
    assert errors(s("Custa menos de R$ 100."), offer(show_price=False))
