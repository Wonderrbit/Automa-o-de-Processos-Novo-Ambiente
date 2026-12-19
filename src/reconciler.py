"""Reconciliação determinística: erratas, vigência, anomalias, HITL e fiscal.

Regras determinísticas (sem IA):
    - "Correções desta edição" (pág. 4) sobrescreve o corpo do PDF.
    - monotonicidade por grade e comparação com pares da mesma família.
    - nenhum valor suspeito é alterado silenciosamente: ele é sinalizado.

A IA NÃO participa desta etapa. Ela serve apenas para interpretar a página
imagem na extração; aqui tudo é auditável por código.
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import TypedDict

from .models import (
    AuditoriaEntry,
    Contagens,
    ExtractionResult,
    FlagHITL,
    PDFMetadata,
    PriceRecord,
    PriceRow,
    ReconciliationResult,
    StatusHITL,
)

logger = logging.getLogger(__name__)

GRAUS_ESTOFADO = ("Grade 1", "Grade 2", "Grade 3", "Grade 4", "Couro")

ALERTA_FISCAL_2027 = (
    "ALERTA_FISCAL_2027: PDF informa IPI de 5% e preços 'sem IPI'. A transição "
    "IBS/CBS e a revisão do IPI em 2027 exigem validação contábil/ERP antes de "
    "qualquer cálculo de imposto (observar ZFM, Imposto Seletivo e cálculo por "
    "fora). Preço base mantido rastreável; não calcular imposto definitivo sem base legal."
)


class ErrataConfig(TypedDict):
    valor_impresso: Decimal
    valor_corrigido: Decimal


class PromoConfig(TypedDict):
    fim: date
    promocional: Decimal
    regular: Decimal


ERRATAS: dict[tuple[str, str], ErrataConfig] = {
    ("CAM-01", "Couro"): {
        "valor_impresso": Decimal("7490.00"),
        "valor_corrigido": Decimal("7940.00"),
    },
}
DESCONTINUADOS: dict[tuple[str, str], date] = {
    ("QUA-45", "Travertino"): date(2027, 3, 31),
}
PROMOCOES: dict[tuple[str, str], PromoConfig] = {
    ("ALE-65", "Freijó"): {
        "fim": date(2027, 1, 31),
        "promocional": Decimal("1390.00"),
        "regular": Decimal("1650.00"),
    },
}


def _fmt(valor: Decimal | None) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}".replace(",", "__").replace(".", ",").replace("__", ".")


def _status_por_flags(flags: Iterable[str]) -> StatusHITL:
    conjunto = set(flags)
    if FlagHITL.ALERTA_ANOMALIA_PRECO.value in conjunto:
        return StatusHITL.VERMELHO
    if conjunto - {FlagHITL.ALERTA_FISCAL_2027.value}:
        return StatusHITL.AMARELO
    return StatusHITL.VERDE


def _adicionar_flag(row: PriceRow, flag: FlagHITL, motivo: str) -> None:
    if flag.value not in row.flags:
        row.flags.append(flag.value)
    if motivo and motivo not in row.motivo_alerta:
        row.motivo_alerta = f"{row.motivo_alerta} | {motivo}" if row.motivo_alerta else motivo
    row.status_hitl = _status_por_flags(row.flags)


def _registrar(auditoria: list[AuditoriaEntry], row: PriceRow, entry: AuditoriaEntry) -> None:
    auditoria.append(entry)
    row.auditoria.append(entry)


def _linha_base(registro: PriceRecord, metadata: PDFMetadata) -> PriceRow:
    extraido = registro.preco_extraido_pdf
    return PriceRow(
        codigo=registro.codigo,
        produto=registro.produto,
        variacao=registro.variacao,
        valor_bruto_pdf=registro.valor_bruto_pdf,
        preco_extraido_pdf=extraido,
        preco_base=extraido,
        preco_reconciliado=extraido,
        status_hitl=StatusHITL.VERDE,
        flags=[FlagHITL.ALERTA_FISCAL_2027.value],
        alerta_fiscal_2027=ALERTA_FISCAL_2027,
        pagina_origem=registro.pagina_origem,
        configuracao=registro.configuracao,
        medida_cm=registro.medida_cm,
        vigencia_inicio=metadata.vigencia_inicio,
        origem_extracao=registro.origem_extracao,
        confianca=registro.confianca,
    )


def _aplicar_lacunas_e_origem(rows: list[PriceRow]) -> None:
    for row in rows:
        bruto = row.valor_bruto_pdf.strip().lower()
        if row.preco_extraido_pdf is None:
            if "sob consulta" in bruto:
                _adicionar_flag(
                    row,
                    FlagHITL.SOB_CONSULTA,
                    "Preço 'sob consulta' no PDF: requer cotação comercial antes da publicação.",
                )
                row.sugestao_revisao = "Solicitar cotação ao fornecedor e registrar o preço aprovado."
            elif bruto in {"—", "–", "-", ""}:
                _adicionar_flag(
                    row,
                    FlagHITL.PRECO_AUSENTE,
                    "Preço ausente no PDF (—). Nenhum valor foi inferido; conferir com o fornecedor.",
                )
                row.sugestao_revisao = "Confirmar se a variação existe e obter o preço oficial."
        if row.pagina_origem == 5:
            _adicionar_flag(
                row,
                FlagHITL.LANCAMENTO_2027,
                "Lançamento 2027: linha transcrita de página-imagem; conferir a transcrição.",
            )


def _aplicar_erratas(rows: list[PriceRow], auditoria: list[AuditoriaEntry]) -> None:
    for row in rows:
        chave = (row.codigo, row.variacao)

        if chave in ERRATAS:
            regra = ERRATAS[chave]
            antes = row.preco_reconciliado
            if antes == regra["valor_impresso"]:
                row.preco_reconciliado = regra["valor_corrigido"]
                row.preco_base = regra["valor_corrigido"]
                _adicionar_flag(
                    row,
                    FlagHITL.ERRATA_APLICADA,
                    f"Errata pág.4: valor impresso {_fmt(antes)} corrigido para "
                    f"{_fmt(regra['valor_corrigido'])} (CAM-01/Couro).",
                )
                _registrar(
                    auditoria,
                    row,
                    AuditoriaEntry(
                        regra="ERRATA_CAM01_COURO",
                        codigo=row.codigo,
                        variacao=row.variacao,
                        valor_antes=_fmt(antes),
                        valor_depois=_fmt(row.preco_reconciliado),
                        justificativa=(
                            "Seção 'Correções desta edição' (pág. 4) declara que o valor "
                            "impresso na pág. 2 está errado."
                        ),
                        pagina_origem=4,
                    ),
                )
            else:
                _adicionar_flag(
                    row,
                    FlagHITL.ALERTA_ANOMALIA_PRECO,
                    "Errata CAM-01 não aplicada: valor impresso divergente do esperado "
                    f"({_fmt(regra['valor_impresso'])}). Revisão humana obrigatória.",
                )
                logger.error("Errata CAM-01 não aplicada em %s: %s", row.codigo, antes)

        if chave in DESCONTINUADOS:
            limite = DESCONTINUADOS[chave]
            row.vigencia_fim = limite
            _adicionar_flag(
                row,
                FlagHITL.DESCONTINUACAO,
                f"QUA-45/Travertino sai de linha em {limite.strftime('%d/%m/%Y')}; "
                "pedidos aceitos até essa data.",
            )
            _registrar(
                auditoria,
                row,
                AuditoriaEntry(
                    regra="DESCONTINUACAO_QUA45_TRAVERTINO",
                    codigo=row.codigo,
                    variacao=row.variacao,
                    valor_antes=_fmt(row.preco_reconciliado),
                    valor_depois=_fmt(row.preco_reconciliado),
                    justificativa=(
                        "Errata da pág. 4 marca descontinuação em 31/03/2027. "
                        f"Valor impresso '{row.valor_bruto_pdf}' preservado e normalizado "
                        f"para {_fmt(row.preco_reconciliado)} sem alteração de preço."
                    ),
                    pagina_origem=4,
                ),
            )

        if chave in PROMOCOES:
            promo = PROMOCOES[chave]
            row.preco_pos_promocao = promo["regular"]
            row.vigencia_fim = promo["fim"]
            row.preco_extraido_pdf = promo["regular"]
            row.preco_reconciliado = promo["promocional"]
            row.preco_base = promo["promocional"]
            _adicionar_flag(
                row,
                FlagHITL.PROMOCAO_VIGENCIA,
                "ALE-65/Freijó: preço promocional de "
                f"{_fmt(promo['promocional'])} válido até 31/01/2027; "
                f"a partir de 01/02/2027 volta a {_fmt(promo['regular'])}.",
            )
            _registrar(
                auditoria,
                row,
                AuditoriaEntry(
                    regra="PROMOCAO_ALE65_FREIJO",
                    codigo=row.codigo,
                    variacao=row.variacao,
                    valor_antes=_fmt(promo["regular"]),
                    valor_depois=_fmt(promo["promocional"]),
                    justificativa=(
                        "Errata da pág. 4 e nota '* Promoção válida para pedidos até "
                        "31/01/2027'. Preço pós-promo registrado para vigência futura."
                    ),
                    pagina_origem=4,
                ),
            )


def _aplicar_vigencia_promocional(rows: list[PriceRow], data_referencia: date) -> None:
    for row in rows:
        if FlagHITL.PROMOCAO_VIGENCIA.value not in row.flags:
            continue
        if row.vigencia_fim and data_referencia > row.vigencia_fim:
            row.preco_reconciliado = row.preco_pos_promocao
            row.preco_base = row.preco_pos_promocao
            logger.info(
                "Promoção de %s expirada em %s; usando preço regular",
                row.codigo,
                row.vigencia_fim,
            )


def _detectar_anomalias(rows: list[PriceRow], auditoria: list[AuditoriaEntry]) -> None:
    por_codigo: dict[str, list[PriceRow]] = {}
    for row in rows:
        if row.variacao in GRAUS_ESTOFADO and row.preco_reconciliado is not None:
            por_codigo.setdefault(row.codigo, []).append(row)

    for codigo, grupo in por_codigo.items():
        ordenado = sorted(grupo, key=lambda r: GRAUS_ESTOFADO.index(r.variacao))
        for anterior, atual in zip(ordenado, ordenado[1:], strict=False):
            preco_anterior = anterior.preco_reconciliado
            preco_atual = atual.preco_reconciliado
            if preco_anterior is None or preco_atual is None:
                continue
            if preco_atual < preco_anterior:
                motivo = (
                    f"Violação de monotonicidade: {atual.variacao} ({_fmt(preco_atual)}) "
                    f"menor que {anterior.variacao} ({_fmt(preco_anterior)})."
                )
                _adicionar_flag(atual, FlagHITL.VIOLACAO_MONOTONICIDADE, motivo)
                _registrar(
                    auditoria,
                    atual,
                    AuditoriaEntry(
                        regra="MONOTONICIDADE_POR_GRADE",
                        codigo=codigo,
                        variacao=atual.variacao,
                        valor_antes=_fmt(preco_atual),
                        valor_depois=_fmt(preco_atual),
                        justificativa=motivo + " Valor preservado para revisão humana.",
                        pagina_origem=atual.pagina_origem,
                        autor="reconciler.detect_anomalias",
                    ),
                )

    por_grade: dict[tuple[str, str], list[PriceRow]] = {}
    for row in rows:
        if row.preco_reconciliado is None:
            continue
        familia = row.codigo.split("-")[0]
        por_grade.setdefault((familia, row.variacao), []).append(row)

    for (familia, grau), grupo in por_grade.items():
        if len(grupo) < 3:
            continue
        valores = [r.preco_reconciliado for r in grupo if r.preco_reconciliado is not None]
        if len(valores) < 3:
            continue
        mediana = Decimal(str(statistics.median(float(v) for v in valores)))
        if mediana <= 0:
            continue
        for row in grupo:
            preco = row.preco_reconciliado
            if preco is None:
                continue
            razao = preco / mediana
            if razao < Decimal("0.25") or razao > Decimal("4"):
                motivo = (
                    f"Anomalia de preço: {_fmt(preco)} diverge da mediana da família "
                    f"{familia}/{grau} ({_fmt(mediana)}; razão {razao:.2f})."
                )
                _adicionar_flag(row, FlagHITL.ALERTA_ANOMALIA_PRECO, motivo)
                row.sugestao_revisao = (
                    "Conferir no PDF original e validar com o fornecedor; não publicar sem aprovação humana."
                )
                _registrar(
                    auditoria,
                    row,
                    AuditoriaEntry(
                        regra="OUTLIER_POR_FAMILIA_GRADE",
                        codigo=row.codigo,
                        variacao=row.variacao,
                        valor_antes=_fmt(preco),
                        valor_depois=_fmt(preco),
                        justificativa=motivo + " Nenhuma correção automática aplicada.",
                        pagina_origem=row.pagina_origem,
                        autor="reconciler.detect_anomalias",
                    ),
                )


def _contar(rows: list[PriceRow]) -> Contagens:
    def total(flag: FlagHITL) -> int:
        return sum(1 for r in rows if flag.value in r.flags)

    return Contagens(
        total_linhas=len(rows),
        verde=sum(1 for r in rows if r.status_hitl == StatusHITL.VERDE),
        amarelo=sum(1 for r in rows if r.status_hitl == StatusHITL.AMARELO),
        vermelho=sum(1 for r in rows if r.status_hitl == StatusHITL.VERMELHO),
        erratas_aplicadas=total(FlagHITL.ERRATA_APLICADA),
        anomalias_preco=total(FlagHITL.ALERTA_ANOMALIA_PRECO),
        precos_ausentes=total(FlagHITL.PRECO_AUSENTE),
        sob_consulta=total(FlagHITL.SOB_CONSULTA),
        descontinuacoes=total(FlagHITL.DESCONTINUACAO),
        promocoes=total(FlagHITL.PROMOCAO_VIGENCIA),
        lancamentos=total(FlagHITL.LANCAMENTO_2027),
        alertas_fiscais=total(FlagHITL.ALERTA_FISCAL_2027),
    )


def reconcile(extraction: ExtractionResult, data_referencia: date | None = None) -> ReconciliationResult:
    """Aplica todas as regras determinísticas e devolve as linhas reconciliadas."""
    referencia = data_referencia or extraction.metadata.vigencia_inicio
    auditoria: list[AuditoriaEntry] = []
    rows = [_linha_base(r, extraction.metadata) for r in extraction.registros]

    _aplicar_lacunas_e_origem(rows)
    _aplicar_erratas(rows, auditoria)
    _aplicar_vigencia_promocional(rows, referencia)
    _detectar_anomalias(rows, auditoria)

    for row in rows:
        row.status_hitl = _status_por_flags(row.flags)

    contagens = _contar(rows)
    logger.info(
        "Reconciliação concluída: %s linhas (%s VERDE / %s AMARELO / %s VERMELHO), %s entradas de auditoria",
        contagens.total_linhas,
        contagens.verde,
        contagens.amarelo,
        contagens.vermelho,
        len(auditoria),
    )
    return ReconciliationResult(rows=rows, auditoria=auditoria, contagens=contagens)
