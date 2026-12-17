from types import SimpleNamespace

from criativo.compliance import check_script, has_errors
from criativo.offers import offer_headlines
from criativo.script import Script


def offer(**kw):
    base = dict(show_price=True, promo_price=89.9, original_price=129.9, discount_pct=30.0, free_shipping=True,
                limited_stock=False, valid_until=None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_textos_de_oferta_sao_verdadeiros_e_passam_na_conformidade():
    o = offer()
    heads = offer_headlines(o)
    assert "Por menos de R$ 100" in heads and "30% de desconto" in heads and "Frete grátis" in heads
    product = SimpleNamespace(facts=[])
    for h in heads:
        s = Script(title="Treine em casa", badge=h, lines=[{"text": "Confira em Saiba Mais."}])
        assert not has_errors(check_script(s, product, o)), h


def test_sem_preco_visivel_nao_mostra_valores():
    heads = offer_headlines(offer(show_price=False, discount_pct=None, free_shipping=False))
    assert heads == []
