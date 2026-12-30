"""Confere o catálogo na API real do BACEN.

Fora da execução padrão. Rode antes de publicar: pytest -m live
"""

from datetime import date

import pytest

from bacendata.wrapper.bacen_sgs import get
from bacendata.wrapper.catalogo import CATALOGO

pytestmark = pytest.mark.live

# Faixa plausível e nº de pontos em 12 meses (diária ~250, meta Selic 365, mensal 12)
FAIXA = {
    1: (2, 15),
    11: (0.005, 0.15),
    12: (0.005, 0.15),
    189: (-5, 8),
    432: (1, 40),
    433: (-2, 5),
    4189: (1, 40),
    4390: (0.1, 3),
    10813: (2, 15),
    13982: (100_000, 900_000),
    20542: (1_000_000, 20_000_000),
    20716: (15, 90),
    20717: (15, 90),
    21083: (0.5, 12),
    21084: (0.5, 15),
    21619: (2, 18),
}


def test_todas_as_series_tem_faixa() -> None:
    assert set(FAIXA) == set(CATALOGO)


@pytest.mark.parametrize("codigo", sorted(CATALOGO))
def test_serie(codigo: int) -> None:
    ano = date.today().year - 1
    df = get(codigo, start=date(ano, 1, 1), end=date(ano, 12, 31))
    minimo, maximo = FAIXA[codigo]
    assert df["valor"].between(minimo, maximo).all()
    if CATALOGO[codigo].periodicidade == "mensal":
        assert len(df) == 12
    else:
        assert len(df) > 200


def test_venda_maior_que_compra() -> None:
    df = get({"venda": 1, "compra": 10813}, last=10).dropna()
    assert (df["venda"] > df["compra"]).all()
