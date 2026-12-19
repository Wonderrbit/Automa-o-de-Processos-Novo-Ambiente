"""Testes unitários das regras determinísticas de reconciliação."""

from datetime import date
from decimal import Decimal

from src.models import FlagHITL, StatusHITL
from src.reconciler import reconcile


def test_cam01_couro_errata_sobrescreve_valor_impresso(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "CAM-01" and r.variacao == "Couro")
    assert linha.valor_bruto_pdf == "7.490,00"
    assert linha.preco_extraido_pdf == Decimal("7490.00")
    assert linha.preco_reconciliado == Decimal("7940.00")
    assert linha.preco_base == Decimal("7940.00")
    assert FlagHITL.ERRATA_APLICADA.value in linha.flags
    assert linha.status_hitl == StatusHITL.AMARELO
    assert any(a.regra == "ERRATA_CAM01_COURO" for a in linha.auditoria)
    assert any(
        a.regra == "ERRATA_CAM01_COURO" and a.valor_antes == "7.490,00" and a.valor_depois == "7.940,00"
        for a in resultado.auditoria
    )


def test_cam01_grau4_marcado_como_preco_ausente(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "CAM-01" and r.variacao == "Grade 4")
    assert linha.valor_bruto_pdf == "—"
    assert linha.preco_reconciliado is None
    assert FlagHITL.PRECO_AUSENTE.value in linha.flags
    assert linha.status_hitl == StatusHITL.AMARELO


def test_jat02_grade2_anomalia_nao_altera_valor(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "JAT-02" and r.variacao == "Grade 2")
    assert linha.valor_bruto_pdf == "1.389,00"
    assert linha.preco_extraido_pdf == Decimal("1389.00")
    assert linha.preco_reconciliado == Decimal("1389.00")
    assert FlagHITL.ALERTA_ANOMALIA_PRECO.value in linha.flags
    assert FlagHITL.VIOLACAO_MONOTONICIDADE.value in linha.flags
    assert linha.status_hitl == StatusHITL.VERMELHO
    assert linha.sugestao_revisao is not None
    assert "1.389,00" in linha.motivo_alerta


def test_jat02_outras_grades_nao_sao_sinalizadas(resultado):
    linhas = [r for r in resultado.rows if r.codigo == "JAT-02" and r.variacao != "Grade 2"]
    assert len(linhas) == 4
    assert all(r.status_hitl == StatusHITL.VERDE for r in linhas)


def test_qua45_travertino_descontinuado_com_vigencia(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "QUA-45" and r.variacao == "Travertino")
    assert linha.valor_bruto_pdf == "R$ 2.350"
    assert linha.preco_reconciliado == Decimal("2350")
    assert linha.vigencia_fim == date(2027, 3, 31)
    assert FlagHITL.DESCONTINUACAO.value in linha.flags
    assert linha.status_hitl == StatusHITL.AMARELO
    assert any(a.regra == "DESCONTINUACAO_QUA45_TRAVERTINO" for a in resultado.auditoria)


def test_ale65_freijo_promocao_e_preco_pos_promo(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "ALE-65" and r.variacao == "Freijó")
    assert linha.valor_bruto_pdf == "R$ 1.650,00 / R$ 1.390,00*"
    assert linha.preco_extraido_pdf == Decimal("1650.00")
    assert linha.preco_reconciliado == Decimal("1390.00")
    assert linha.preco_pos_promocao == Decimal("1650.00")
    assert linha.vigencia_fim == date(2027, 1, 31)
    assert FlagHITL.PROMOCAO_VIGENCIA.value in linha.flags
    assert linha.status_hitl == StatusHITL.AMARELO


def test_ale65_apos_promocao_usa_preco_regular(extracao):
    resultado = reconcile(extracao, data_referencia=date(2027, 2, 1))
    linha = next(r for r in resultado.rows if r.codigo == "ALE-65" and r.variacao == "Freijó")
    assert linha.preco_reconciliado == Decimal("1650.00")


def test_ipe01_couro_sob_consulta(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "IPE-01" and r.variacao == "Couro")
    assert linha.valor_bruto_pdf == "sob consulta"
    assert linha.preco_reconciliado is None
    assert FlagHITL.SOB_CONSULTA.value in linha.flags
    assert linha.status_hitl == StatusHITL.AMARELO


def test_ard160_laca_colorida_sob_consulta(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "ARD-160" and r.variacao == "Laca colorida")
    assert linha.valor_bruto_pdf == "sob consulta"
    assert FlagHITL.SOB_CONSULTA.value in linha.flags


def test_juc01_grau4_lancamento_com_preco_ausente(resultado):
    linha = next(r for r in resultado.rows if r.codigo == "JUC-01" and r.variacao == "Grade 4")
    assert linha.pagina_origem == 5
    assert linha.valor_bruto_pdf == "—"
    assert linha.preco_reconciliado is None
    assert FlagHITL.LANCAMENTO_2027.value in linha.flags
    assert FlagHITL.PRECO_AUSENTE.value in linha.flags


def test_lancamentos_2027_incluidos(resultado):
    lancamentos = [r for r in resultado.rows if r.codigo in {"JUC-01", "CAL-01"}]
    assert len(lancamentos) == 7
    assert resultado.contagens.lancamentos == 7


def test_alerta_fiscal_2027_em_todas_as_linhas(resultado):
    assert resultado.contagens.alertas_fiscais == resultado.contagens.total_linhas
    for linha in resultado.rows:
        assert FlagHITL.ALERTA_FISCAL_2027.value in linha.flags
        assert "IBS/CBS" in linha.alerta_fiscal_2027
        assert "ZFM" in linha.alerta_fiscal_2027
        assert "Imposto Seletivo" in linha.alerta_fiscal_2027
        assert "não calcular imposto definitivo" in linha.alerta_fiscal_2027
        assert linha.preco_base == linha.preco_reconciliado


def test_metadados_de_reforma_tributaria(extracao):
    meta = extracao.metadata
    assert meta.vigencia_inicio == date(2027, 1, 4)
    assert meta.ipi_pdf_pct == Decimal("5")
    assert meta.regra_com_pct == Decimal("8")
    assert meta.paginas_imagem == [5]


def test_contagens_e_fila_hitl(resultado):
    c = resultado.contagens
    assert c.total_linhas == 104
    assert c.verde == 90
    assert c.amarelo == 13
    assert c.vermelho == 1
    assert c.erratas_aplicadas == 1
    assert c.anomalias_preco == 1
    assert c.precos_ausentes == 2
    assert c.sob_consulta == 2
    assert c.descontinuacoes == 1
    assert c.promocoes == 1
    assert c.verde + c.amarelo + c.vermelho == c.total_linhas
