"""Exportação da planilha padronizada em XLSX (4 abas)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from .models import (
    Contagens,
    ExecutionMetrics,
    ExtractionResult,
    FlagHITL,
    ReconciliationResult,
    StatusHITL,
)
from .reconciler import ALERTA_FISCAL_2027

logger = logging.getLogger(__name__)

COR_CABECALHO = "1F3864"
COR_VERDE = "C6EFCE"
COR_AMARELO = "FFEB9C"
COR_VERMELHO = "FFC7CE"
COR_TITULO = "D9E1F2"


def _valor(valor: Any) -> Any:
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, (list, tuple, set)):
        return ", ".join(str(v) for v in valor)
    if valor is None:
        return ""
    return valor


def _cabecalho(ws: Worksheet, colunas: list[str]) -> None:
    ws.append(colunas)
    for celula in ws[1]:
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor=COR_CABECALHO)
        celula.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30


def _larguras(ws: Worksheet, larguras: dict[str, int]) -> None:
    for coluna, largura in larguras.items():
        ws.column_dimensions[coluna].width = largura


def _formatar_moeda(ws: Worksheet, colunas: Iterable[str]) -> None:
    for letra in colunas:
        for celula in ws[letra][1:]:
            celula.number_format = '#,##0.00;[Red]-#,##0.00;"—"'


def _formatar_status(ws: Worksheet, coluna: str) -> None:
    cores = {
        StatusHITL.VERDE.value: COR_VERDE,
        StatusHITL.AMARELO.value: COR_AMARELO,
        StatusHITL.VERMELHO.value: COR_VERMELHO,
    }
    for celula in ws[coluna][1:]:
        cor = cores.get(str(celula.value))
        if cor:
            celula.fill = PatternFill("solid", fgColor=cor)
            celula.font = Font(bold=True)


def _aba_precos(wb: Workbook, resultado: ReconciliationResult) -> None:
    ws = wb.create_sheet("Precos_Padronizados")
    colunas = [
        "codigo",
        "produto",
        "variacao",
        "valor_bruto_pdf",
        "preco_reconciliado",
        "preco_base",
        "preco_extraido_pdf",
        "status_hitl",
        "motivo_alerta",
        "alerta_fiscal_2027",
        "pagina_origem",
        "flags",
        "configuracao",
        "medida_cm",
        "vigencia_inicio",
        "vigencia_fim",
        "preco_pos_promocao",
        "origem_extracao",
        "confianca",
        "sugestao_revisao",
    ]
    _cabecalho(ws, colunas)
    for row in resultado.rows:
        ws.append(
            [
                _valor(row.codigo),
                _valor(row.produto),
                _valor(row.variacao),
                _valor(row.valor_bruto_pdf),
                _valor(row.preco_reconciliado),
                _valor(row.preco_base),
                _valor(row.preco_extraido_pdf),
                row.status_hitl.value,
                _valor(row.motivo_alerta),
                _valor(row.alerta_fiscal_2027),
                row.pagina_origem,
                _valor(row.flags),
                _valor(row.configuracao),
                _valor(row.medida_cm),
                _valor(row.vigencia_inicio),
                _valor(row.vigencia_fim),
                _valor(row.preco_pos_promocao),
                row.origem_extracao.value,
                row.confianca,
                _valor(row.sugestao_revisao),
            ]
        )
    _larguras(
        ws,
        {
            "A": 12,
            "B": 26,
            "C": 22,
            "D": 24,
            "E": 18,
            "F": 16,
            "G": 18,
            "H": 14,
            "I": 62,
            "J": 62,
            "K": 14,
            "L": 42,
            "M": 26,
            "N": 20,
            "O": 16,
            "P": 16,
            "Q": 18,
            "R": 24,
            "S": 12,
            "T": 50,
        },
    )
    _formatar_moeda(ws, ["E", "F", "G", "Q"])
    _formatar_status(ws, "H")
    for letra in ("I", "J", "L", "T"):
        for celula in ws[letra][1:]:
            celula.alignment = Alignment(wrap_text=True, vertical="top")
    ws.auto_filter.ref = ws.dimensions
    logger.info("Aba Precos_Padronizados: %s linhas", len(resultado.rows))


def _aba_fila_hitl(wb: Workbook, resultado: ReconciliationResult) -> None:
    ws = wb.create_sheet("Fila_Conferencia_Humana")
    _cabecalho(
        ws,
        [
            "codigo",
            "produto",
            "variacao",
            "status_hitl",
            "flags",
            "motivo_alerta",
            "valor_bruto_pdf",
            "preco_reconciliado",
            "acao_requerida",
            "sugestao_revisao",
            "regra_aplicada",
            "valor_antes",
            "valor_depois",
            "justificativa_auditoria",
            "pagina_origem",
        ],
    )
    selecionadas = [
        r
        for r in resultado.rows
        if r.status_hitl in {StatusHITL.AMARELO, StatusHITL.VERMELHO}
        or FlagHITL.ERRATA_APLICADA.value in r.flags
    ]
    for row in selecionadas:
        regras = [a.regra for a in row.auditoria]
        antes = [a.valor_antes for a in row.auditoria]
        depois = [a.valor_depois for a in row.auditoria]
        justificativas = [a.justificativa for a in row.auditoria]
        acao = (
            "BLOQUEAR publicação até aprovação humana"
            if row.status_hitl == StatusHITL.VERMELHO
            else "Confirmar/complementar antes da publicação"
        )
        ws.append(
            [
                row.codigo,
                row.produto,
                row.variacao,
                row.status_hitl.value,
                _valor(row.flags),
                _valor(row.motivo_alerta),
                _valor(row.valor_bruto_pdf),
                _valor(row.preco_reconciliado),
                acao,
                _valor(row.sugestao_revisao),
                _valor(regras),
                _valor(antes),
                _valor(depois),
                _valor(justificativas),
                row.pagina_origem,
            ]
        )
    _larguras(
        ws,
        {
            "A": 12,
            "B": 26,
            "C": 22,
            "D": 14,
            "E": 44,
            "F": 62,
            "G": 24,
            "H": 18,
            "I": 40,
            "J": 48,
            "K": 34,
            "L": 18,
            "M": 18,
            "N": 70,
            "O": 14,
        },
    )
    _formatar_moeda(ws, ["H"])
    _formatar_status(ws, "D")
    for letra in ("E", "F", "I", "J", "K", "N"):
        for celula in ws[letra][1:]:
            celula.alignment = Alignment(wrap_text=True, vertical="top")
    ws.auto_filter.ref = ws.dimensions
    logger.info("Aba Fila_Conferencia_Humana: %s linhas", len(selecionadas))
    return None


def _aba_regras(wb: Workbook, extracao: ExtractionResult) -> None:
    ws = wb.create_sheet("Regras_e_Vigencia")
    _cabecalho(ws, ["item", "descricao", "origem"])
    meta = extracao.metadata
    itens: list[tuple[str, str, str]] = [
        (
            "Tabela e vigência",
            f"{meta.fornecedor} — {meta.titulo} {meta.numero_tabela}; "
            f"vigência a partir de {meta.vigencia_inicio.isoformat()}; "
            f"substitui a tabela {meta.substitui or 'anterior'}.",
            "pág. 1 (texto)",
        ),
        (
            "Moeda e IPI",
            f"Preços em {meta.moeda} por unidade, sem IPI. O IPI de "
            f"{meta.ipi_pdf_pct}% é destacado na nota fiscal.",
            "pág. 1, condição 1",
        ),
        (
            "Regra COM (tecido do cliente)",
            f"Usar o preço da Grade 1 e somar {meta.regra_com_pct}%. O cliente envia 10% a mais de tecido.",
            "pág. 1, condição 5",
        ),
        (
            "Entrega e produção",
            "Entrega na cidade do Rio de Janeiro; outras cidades, frete cotado à parte. "
            "Prazo de produção: 45 dias úteis após confirmação do pedido e sinal. "
            "Pagamento: 30% de sinal e restante na entrega; 3% de desconto à vista.",
            "pág. 1, condições 2-4",
        ),
        (
            "Medidas",
            "Largura × profundidade × altura em centímetros, com variação de até 2 cm.",
            "pág. 1, condição 6",
        ),
        (
            "Errata CAM-01 (Couro)",
            "Valor impresso 7.490,00 (pág. 2) corrigido para 7.940,00. "
            "Auditoria registrada; status AMARELO até confirmação humana.",
            "pág. 4, Correções desta edição",
        ),
        (
            "Errata QUA-45 (Travertino)",
            "Sai de linha em 31/03/2027; pedidos aceitos até essa data. "
            "Preço impresso preservado e rastreável.",
            "pág. 4, Correções desta edição",
        ),
        (
            "Errata ALE-65 (Freijó)",
            "Preço promocional 1.390,00 válido para pedidos até 31/01/2027; "
            "após essa data volta a valer 1.650,00. Alerta de vigência ativo.",
            "pág. 4, Correções desta edição",
        ),
        (
            "Anomalia JAT-02 (Grade 2)",
            "Valor impresso 1.389,00 destoa dos pares da família (12k–16k). "
            "NÃO foi alterado: bloqueio VERMELHO e revisão humana obrigatória.",
            "pág. 2 + regra determinística",
        ),
        (
            "Lacunas e consulta",
            "CAM-01/Grade 4 e JUC-01/Grade 4: PRECO_AUSENTE. "
            "IPE-01/Couro e ARD-160/Laca colorida: SOB_CONSULTA. "
            "Nenhum valor foi inferido.",
            "págs. 2, 4 e 5",
        ),
        (
            "Lançamentos 2027",
            "JUC-01 e CAL-01 incluídos a partir da pág. 5 (página-imagem). "
            "Transcrição revisada e sinalizada para conferência.",
            "pág. 5 (visão/fixture)",
        ),
        (
            "Semáforo HITL",
            "VERDE = sem pendência; AMARELO = confirmar/complementar; "
            "VERMELHO = bloquear publicação até aprovação. "
            "ALERTA_FISCAL_2027 não altera o preço base.",
            "reconciler.py",
        ),
        ("NOTA - Reforma Tributária 2027", ALERTA_FISCAL_2027, "governança"),
    ]
    for condicao in meta.condicoes_gerais:
        itens.append(("Condição geral", condicao, "pág. 1 (texto)"))
    for item, descricao, origem in itens:
        ws.append([item, descricao, origem])
    _larguras(ws, {"A": 34, "B": 110, "C": 32})
    for celula in ws["B"][1:]:
        celula.alignment = Alignment(wrap_text=True, vertical="top")
    ws.auto_filter.ref = ws.dimensions
    logger.info("Aba Regras_e_Vigencia: %s itens", len(itens))


def _aba_auditoria(
    wb: Workbook,
    extracao: ExtractionResult,
    resultado: ReconciliationResult,
    metrics: ExecutionMetrics,
) -> None:
    ws = wb.create_sheet("Auditoria_Execucao")
    _cabecalho(ws, ["metrica", "valor", "detalhe"])
    c: Contagens = metrics.contagens
    linhas: list[tuple[str, Any, str]] = [
        ("versao_pipeline", metrics.versao_pipeline, ""),
        ("executado_em", metrics.executado_em.isoformat(timespec="seconds"), ""),
        ("arquivo_pdf", metrics.arquivo_pdf, ""),
        ("sha256_pdf", metrics.sha256_pdf, "Integridade do documento processado"),
        ("modo", metrics.modo, "padrao | offline | fixture"),
        ("provedor_vision", metrics.provedor_vision, "IA apenas na página-imagem"),
        ("modelo_vision", metrics.modelo_vision, "Structured Outputs (Pydantic)"),
        ("latencia_total_ms", metrics.latencia_total_ms, "Inclui leitura, IA e reconciliação"),
        ("latencia_vision_ms", metrics.latencia_vision_ms or 0, "Somente chamada de IA"),
        ("custo_estimado_usd", float(metrics.custo_estimado_usd), "Estimativa por tokens"),
        ("paginas_imagem", _valor(extracao.metadata.paginas_imagem), "Páginas sem texto nativo"),
        ("total_linhas", c.total_linhas, "Linhas na aba Precos_Padronizados"),
        ("verde", c.verde, "Sem pendência"),
        ("amarelo", c.amarelo, "Requer conferência"),
        ("vermelho", c.vermelho, "Bloqueia publicação"),
        ("erratas_aplicadas", c.erratas_aplicadas, "CAM-01/Couro"),
        ("anomalias_preco", c.anomalias_preco, "JAT-02/Grade 2"),
        ("precos_ausentes", c.precos_ausentes, "CAM-01/G4 e JUC-01/G4"),
        ("sob_consulta", c.sob_consulta, "IPE-01/Couro e ARD-160/Laca colorida"),
        ("descontinuacoes", c.descontinuacoes, "QUA-45/Travertino"),
        ("promocoes", c.promocoes, "ALE-65/Freijó"),
        ("lancamentos", c.lancamentos, "JUC-01 e CAL-01"),
        ("alertas_fiscais", c.alertas_fiscais, "Flag ALERTA_FISCAL_2027 em todas as linhas"),
        ("entradas_auditoria", len(resultado.auditoria), "Regras determinísticas aplicadas"),
        ("avisos", _valor(metrics.avisos) or "nenhum", "Fallbacks e falhas de IA"),
    ]
    for metrica, valor, detalhe in linhas:
        ws.append([metrica, _valor(valor), detalhe])

    inicio = ws.max_row + 2
    ws.cell(row=inicio, column=1, value="Trilha de auditoria das regras aplicadas")
    ws.cell(row=inicio, column=1).font = Font(bold=True, color="1F3864")
    cabecalho_aud = inicio + 1
    for col, nome in enumerate(
        [
            "regra",
            "codigo",
            "variacao",
            "valor_antes",
            "valor_depois",
            "justificativa",
            "pagina_origem",
            "autor",
        ],
        start=1,
    ):
        celula = ws.cell(row=cabecalho_aud, column=col, value=nome)
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor=COR_CABECALHO)
    for i, entry in enumerate(resultado.auditoria, start=cabecalho_aud + 1):
        for col, valor in enumerate(
            [
                entry.regra,
                entry.codigo,
                entry.variacao,
                entry.valor_antes,
                entry.valor_depois,
                entry.justificativa,
                entry.pagina_origem,
                entry.autor,
            ],
            start=1,
        ):
            ws.cell(row=i, column=col, value=valor)
    _larguras(ws, {"A": 30, "B": 64, "C": 74, "D": 20, "E": 20, "F": 80, "G": 16, "H": 30})
    for celula in ws["B"][1:]:
        celula.alignment = Alignment(wrap_text=True, vertical="top")
    logger.info("Aba Auditoria_Execucao: %s metricas", len(linhas))


def exportar_xlsx(
    extracao: ExtractionResult,
    resultado: ReconciliationResult,
    metrics: ExecutionMetrics,
    caminho: str | Path,
) -> Path:
    """Gera o XLSX com as quatro abas exigidas."""
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    _aba_precos(wb, resultado)
    _aba_fila_hitl(wb, resultado)
    _aba_regras(wb, extracao)
    _aba_auditoria(wb, extracao, resultado, metrics)
    wb.save(destino)
    logger.info("Planilha exportada: %s", destino)
    return destino
