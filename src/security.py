"""Guardrails de segurança e validação rígida do payload HITL.

Runtime Python usa Pydantic v2 strict (equivalente aos schemas Zod em
``contracts/payload.schema.ts``). n8n Cloud não permite importar pacotes nos
Code nodes, por isso lá a validação é embutida e determinística.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 512_000
MAX_ITENS = 500
MAX_TEXTO = 4000
MAX_RUN_ID = 128
CODIGO_RE = re.compile(r"^[A-Z]{3}-\d{2,3}$")
STATUS_PERMITIDO = {"VERDE", "AMARELO", "VERMELHO"}
FLAG_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,48}$")

PADROES_INJECAO = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"desconsidere\s+(todas\s+)?as\s+instruções", re.I),
    re.compile(r"system\s*:\s*", re.I),
    re.compile(r"<\s*\|\s*im_start\s*\|", re.I),
    re.compile(r"you\s+are\s+now\s+(a|an)\s+", re.I),
    re.compile(r"reveal\s+(your|the)\s+(system\s+)?prompt", re.I),
)

PADROES_PII = (
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "[CPF_REDACTED]"),
    (re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b"), "[CNPJ_REDACTED]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[EMAIL_REDACTED]"),
    (re.compile(r"\b\(?\d{2}\)?\s*\d{4,5}-?\d{4}\b"), "[PHONE_REDACTED]"),
)


class GuardrailError(ValueError):
    """Violação de política de segurança; nunca é silenciada."""


class EventoGuardrail(BaseModel):
    regra: str
    severidade: Literal["BAIXA", "MEDIA", "ALTA", "CRITICA"]
    acao: Literal["BLOQUEADO", "SANITIZADO", "AVISADO"]
    detalhe: dict[str, Any] = Field(default_factory=dict)


class ResumoPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    total_linhas: int = Field(ge=0, le=100_000)
    verde: int = Field(ge=0)
    amarelo: int = Field(ge=0)
    vermelho: int = Field(ge=0)
    itens_para_revisao: int = Field(ge=0, le=MAX_ITENS)


class ItemRevisao(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    codigo: str = Field(min_length=5, max_length=10)
    produto: str = Field(min_length=1, max_length=MAX_TEXTO)
    variacao: str = Field(min_length=1, max_length=80)
    status_hitl: str
    flags: list[str] = Field(max_length=32)
    valor_bruto_pdf: str = Field(max_length=120)
    preco_extraido_pdf: str | None = Field(default=None, max_length=30)
    preco_reconciliado: str | None = Field(default=None, max_length=30)
    motivo_alerta: str = Field(default="", max_length=MAX_TEXTO)
    sugestao_revisao: str | None = Field(default=None, max_length=MAX_TEXTO)
    pagina_origem: int = Field(ge=1, le=10000)
    auditoria: list[dict[str, Any]] = Field(default_factory=list, max_length=64)

    @field_validator("codigo")
    @classmethod
    def codigo_valido(cls, valor: str) -> str:
        if not CODIGO_RE.fullmatch(valor):
            raise GuardrailError(f"codigo fora do formato permitido: {valor!r}")
        return valor

    @field_validator("status_hitl")
    @classmethod
    def status_valido(cls, valor: str) -> str:
        if valor not in STATUS_PERMITIDO:
            raise GuardrailError(f"status_hitl inválido: {valor!r}")
        return valor

    @field_validator("flags")
    @classmethod
    def flags_validas(cls, valores: list[str]) -> list[str]:
        for valor in valores:
            if not FLAG_RE.fullmatch(valor):
                raise GuardrailError(f"flag inválida: {valor!r}")
        return valores


class PayloadHITL(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event: Literal["tabela_precos.reconciliada"]
    run_id: str = Field(min_length=8, max_length=MAX_RUN_ID)
    timestamp: str = Field(max_length=40)
    origem: Literal["novo-ambiente-price-case"]
    resumo: ResumoPayload
    itens_revisao: list[ItemRevisao] = Field(max_length=MAX_ITENS)
    erratas_aplicadas: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_ITENS)
    fiscal_2027: dict[str, Any]
    metricas: dict[str, Any]
    planilha: str = Field(max_length=300)

    @field_validator("run_id")
    @classmethod
    def run_id_seguro(cls, valor: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", valor):
            raise GuardrailError("run_id contém caracteres não permitidos")
        return valor

    @field_validator("timestamp")
    @classmethod
    def timestamp_recente(cls, valor: str) -> str:
        try:
            parseado = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError as exc:
            raise GuardrailError("timestamp não é ISO-8601 válido") from exc
        agora = datetime.now(UTC)
        referencia = parseado if parseado.tzinfo else parseado.replace(tzinfo=UTC)
        if referencia > agora + timedelta(minutes=5):
            raise GuardrailError("timestamp no futuro (possível replay)")
        if agora - referencia > timedelta(days=7):
            raise GuardrailError("timestamp muito antigo (possível replay)")
        return valor

    @field_validator("planilha")
    @classmethod
    def planilha_segura(cls, valor: str) -> str:
        if ".." in valor or valor.startswith("/") or "\\" in valor and "output" not in valor:
            raise GuardrailError("caminho de planilha não permitido")
        return valor

    @model_validator(mode="after")
    def consistencia_contadores(self) -> PayloadHITL:
        if len(self.itens_revisao) != self.resumo.itens_para_revisao:
            raise GuardrailError("resumo.itens_para_revisao diverge de itens_revisao")
        return self


def validar_payload(
    dados: dict[str, Any] | bytes | str,
    *,
    segredo_hmac: str | None = None,
    assinatura: str | None = None,
) -> tuple[PayloadHITL, list[EventoGuardrail]]:
    """Valida payload e assinatura. Levanta GuardrailError em qualquer falha."""
    eventos: list[EventoGuardrail] = []
    if isinstance(dados, bytes):
        if len(dados) > MAX_PAYLOAD_BYTES:
            raise GuardrailError("payload excede tamanho máximo")
        try:
            import json

            dados = json.loads(dados.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise GuardrailError("payload não é JSON válido") from exc

    if segredo_hmac:
        if not assinatura:
            raise GuardrailError("assinatura HMAC ausente")
        corpo = dados if isinstance(dados, str) else _json_compacto(dados)
        esperado = hmac.new(segredo_hmac.encode("utf-8"), corpo.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(esperado, assinatura):
            raise GuardrailError("assinatura HMAC inválida")
        eventos.append(EventoGuardrail(regra="HMAC", severidade="ALTA", acao="AVISADO"))

    try:
        payload = PayloadHITL.model_validate(dados)
    except Exception as exc:
        raise GuardrailError(f"payload rejeitado: {type(exc).__name__}: {exc}") from exc

    for item in payload.itens_revisao:
        for campo in ("produto", "motivo_alerta", "sugestao_revisao"):
            valor = item.produto if campo == "produto" else getattr(item, campo)
            if valor and verificar_injecao(valor):
                raise GuardrailError(f"possível prompt injection em {item.codigo}/{campo}")

    logger.info("Payload validado: %s itens, run_id=%s", len(payload.itens_revisao), payload.run_id)
    return payload, eventos


def _json_compacto(dados: Any) -> str:
    import json

    return json.dumps(dados, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def verificar_injecao(texto: str) -> bool:
    return any(padrao.search(texto) for padrao in PADROES_INJECAO)


class PromptInjectionGuard:
    """Bloqueia texto suspeito antes de virar contexto do LLM/mensagem."""

    @staticmethod
    def verificar(texto: str, *, codigo: str = "") -> EventoGuardrail | None:
        if verificar_injecao(texto):
            logger.error("Prompt injection detectado em %s", codigo or "texto")
            return EventoGuardrail(
                regra="PROMPT_INJECTION",
                severidade="CRITICA",
                acao="BLOQUEADO",
                detalhe={"codigo": codigo},
            )
        return None


class PIIGuard:
    """Redaction aplicada a logs e mensagens antes de persistir."""

    @staticmethod
    def redact(texto: str) -> str:
        resultado = texto
        for padrao, substituto in PADROES_PII:
            resultado = padrao.sub(substituto, resultado)
        return resultado


class UrlGuard:
    """Previne SSRF: só permite bases de LLM em allowlist explícita."""

    @staticmethod
    def validar(url: str) -> str:
        permitidas = [
            u.strip()
            for u in os.getenv(
                "LLM_BASE_URL_ALLOWLIST", "https://openrouter.ai/api/v1,https://api.openai.com/v1"
            ).split(",")
            if u.strip()
        ]
        if not any(url.rstrip("/").startswith(p.rstrip("/")) for p in permitidas):
            raise GuardrailError(f"URL de LLM fora da allowlist: {url}")
        return url


class PathGuard:
    """Impede path traversal e leitura fora do diretório autorizado."""

    @staticmethod
    def validar(caminho: str | Path, base: str | Path) -> Path:
        base_resolvida = Path(base).resolve()
        alvo = (Path(caminho) if Path(caminho).is_absolute() else base_resolvida / caminho).resolve()
        if not alvo.is_relative_to(base_resolvida):
            raise GuardrailError("caminho fora do diretório permitido")
        if not alvo.is_file():
            raise GuardrailError("arquivo inexistente")
        return alvo
