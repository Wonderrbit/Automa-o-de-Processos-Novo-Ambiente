from pathlib import Path

import pytest

from src.models import ExtractionResult
from src.reconciler import reconcile

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def extracao() -> ExtractionResult:
    caminho = RAIZ / "data" / "extracao_pdf_fixture.json"
    return ExtractionResult.model_validate_json(caminho.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def resultado(extracao: ExtractionResult):
    return reconcile(extracao)


def linha(resultado, codigo: str, variacao: str):
    encontrada = next(
        (r for r in resultado.rows if r.codigo == codigo and r.variacao == variacao),
        None,
    )
    assert encontrada is not None, f"{codigo}/{variacao} não encontrado"
    return encontrada
