"""Modelos de dados compartilhados pelo pipeline de preços.

Camada deterministica: nenhuma IA e nenhuma rede são utilizadas aqui.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StatusHITL(StrEnum):
    """Semáforo de governança da linha de preço."""

    VERDE = "VERDE"
    AMARELO = "AMARELO"
    VERMELHO = "VERMELHO"


class OrigemExtracao(StrEnum):
    TEXTO_PDF = "texto_pdf"
    VISAO_LLM = "visao_llm"
    FIXTURE_VISAO_REVISADA = "fixture_visao_revisada"


class FlagHITL(StrEnum):
    ERRATA_APLICADA = "ERRATA_APLICADA"
    DESCONTINUACAO = "DESCONTINUACAO"
    PROMOCAO_VIGENCIA = "PROMOCAO_VIGENCIA"
    ALERTA_ANOMALIA_PRECO = "ALERTA_ANOMALIA_PRECO"
    PRECO_AUSENTE = "PRECO_AUSENTE"
    SOB_CONSULTA = "SOB_CONSULTA"
    ALERTA_FISCAL_2027 = "ALERTA_FISCAL_2027"
    LANCAMENTO_2027 = "LANCAMENTO_2027"
    VIOLACAO_MONOTONICIDADE = "VIOLACAO_MONOTONICIDADE"


class PriceRecord(BaseModel):
    """Registro bruto extraído do PDF, antes de qualquer reconciliação."""

    model_config = ConfigDict(use_enum_values=False)

    codigo: str
    produto: str
    variacao: str
    valor_bruto_pdf: str
    pagina_origem: int
    preco_extraido_pdf: Decimal | None = None
    configuracao: str | None = None
    medida_cm: str | None = None
    origem_extracao: OrigemExtracao = OrigemExtracao.TEXTO_PDF
    confianca: float = 1.0
    observacao_extracao: str | None = None
    dados_extras: dict[str, Any] = Field(default_factory=dict)


class PDFMetadata(BaseModel):
    """Metadados de governança lidos da capa e das condições gerais."""

    model_config = ConfigDict(use_enum_values=False)

    fornecedor: str
    titulo: str
    numero_tabela: str
    vigencia_inicio: date
    substitui: str | None = None
    moeda: str = "BRL"
    ipi_pdf_pct: Decimal = Decimal("5")
    regra_com_pct: Decimal = Decimal("8")
    condicoes_gerais: list[str] = Field(default_factory=list)
    arquivo_origem: str = ""
    total_paginas: int = 0
    paginas_imagem: list[int] = Field(default_factory=list)
    sha256_arquivo: str = ""


class ExtractionResult(BaseModel):
    """Saída da etapa de extração (IA estruturada + determinística)."""

    model_config = ConfigDict(use_enum_values=False)

    metadata: PDFMetadata
    registros: list[PriceRecord]
    avisos: list[str] = Field(default_factory=list)
    modelo_vision: str | None = None
    provedor_vision: str | None = None
    latencia_vision_ms: int | None = None
    custo_estimado_usd: Decimal | None = None
    paginas_cache_hit: list[int] = Field(default_factory=list)
    iniciado_em: datetime = Field(default_factory=datetime.now)
    finalizado_em: datetime | None = None


class AuditoriaEntry(BaseModel):
    """Trilha de auditoria de uma regra determinística aplicada."""

    regra: str
    codigo: str
    variacao: str
    valor_antes: str | None
    valor_depois: str | None
    justificativa: str
    pagina_origem: int
    autor: str = "reconciler.deterministico"


class PriceRow(BaseModel):
    """Linha reconciliada, pronta para exportação e para o HITL."""

    model_config = ConfigDict(use_enum_values=False)

    codigo: str
    produto: str
    variacao: str
    valor_bruto_pdf: str
    preco_extraido_pdf: Decimal | None
    preco_base: Decimal | None
    preco_reconciliado: Decimal | None
    status_hitl: StatusHITL
    flags: list[str] = Field(default_factory=list)
    motivo_alerta: str = ""
    alerta_fiscal_2027: str = ""
    pagina_origem: int
    configuracao: str | None = None
    medida_cm: str | None = None
    vigencia_inicio: date | None = None
    vigencia_fim: date | None = None
    preco_pos_promocao: Decimal | None = None
    sugestao_revisao: str | None = None
    auditoria: list[AuditoriaEntry] = Field(default_factory=list)
    origem_extracao: OrigemExtracao = OrigemExtracao.TEXTO_PDF
    confianca: float = 1.0


class Contagens(BaseModel):
    total_linhas: int = 0
    verde: int = 0
    amarelo: int = 0
    vermelho: int = 0
    erratas_aplicadas: int = 0
    anomalias_preco: int = 0
    precos_ausentes: int = 0
    sob_consulta: int = 0
    descontinuacoes: int = 0
    promocoes: int = 0
    lancamentos: int = 0
    alertas_fiscais: int = 0


class ReconciliationResult(BaseModel):
    """Saída da etapa determinística de reconciliação."""

    rows: list[PriceRow]
    auditoria: list[AuditoriaEntry]
    contagens: Contagens


class ExecutionMetrics(BaseModel):
    """Metadados de execução para a aba Auditoria_Execucao."""

    versao_pipeline: str = "1.0.0"
    executado_em: datetime = Field(default_factory=datetime.now)
    arquivo_pdf: str = ""
    sha256_pdf: str = ""
    provedor_vision: str = "none"
    modelo_vision: str = "none"
    latencia_total_ms: int = 0
    latencia_vision_ms: int | None = None
    custo_estimado_usd: Decimal = Decimal("0")
    modo: str = "padrao"
    contagens: Contagens = Field(default_factory=Contagens)
    avisos: list[str] = Field(default_factory=list)
