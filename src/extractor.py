"""Extração da tabela de preços em PDF.

Onde entra a IA:
    Somente nas páginas que são imagem (pág. 5, "Lançamentos 2027"), via
    Structured Outputs (Pydantic) em um endpoint OpenAI-compatible
    (OpenRouter / Gemini / OpenAI). A resposta é validada pelo schema.

Onde entram regras determinísticas:
    Parse das páginas 2, 3 e 4 com PyMuPDF + expressões regulares e
    extração dos metadados da capa (vigência, IPI, regra COM).

Fallback:
    Sem chave de API ou com falha de rede, a pág. 5 é lida de um fixture
    revisado por humano em ``data/lancamentos_2027_fixture.json``. A origem
    fica explícita em ``registro.origem_extracao`` e em ``avisos``.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import fitz
from pydantic import BaseModel, Field

from .models import (
    ExtractionResult,
    OrigemExtracao,
    PDFMetadata,
    PriceRecord,
)

logger = logging.getLogger(__name__)

GRAUS_ESTOFADO = ("Grade 1", "Grade 2", "Grade 3", "Grade 4", "Couro")
CODIGO_RE = re.compile(r"^([A-Z]{3}-\d{2,3})$")
CODIGO_LINHA_RE = re.compile(r"^([A-Z]{3}-\d{2,3})\s+[·×]\s+(.+)$")
MEDIDA_RE = re.compile(r"\d+\s*×\s*\d+")
PRECO_RE = re.compile(r"^\d{1,3}(?:\.\d{3})*(?:,\d{2})?$")
PRECO_PONTO_RE = re.compile(r"^\d{1,3}(?:\.\d{3})?$")
AUSENTE_TOKENS = {"—", "–", "-", "", "n/a", "na", "sem preço"}
RODAPE_PREFIXOS = (
    "oficina modelo",
    "tabela de preços nº",
    "página ",
    "documento fictício",
    "correções desta edição",
    "•",
    "continua na próxima página",
    "preços em r$ por unidade",
    "almofadas decorativas",
    "* promoção",
)


class RegistroVisao(BaseModel):
    codigo: str
    produto: str
    variacao: str
    valor_bruto_pdf: str
    preco_extraido_pdf: str | None = None
    dados_extras: dict[str, Any] = Field(default_factory=dict)


class ExtracaoVisao(BaseModel):
    pagina: int
    registros: list[RegistroVisao]
    observacoes: str = ""


def parse_valor_monetario(token: str) -> Decimal | None:
    """Converte o token impresso em Decimal. Nunca inventa valores."""
    bruto = (token or "").strip()
    limpo = bruto.replace("R$", "").replace("\xa0", " ").strip()
    limpo = re.sub(r"\s+", " ", limpo)
    if limpo.lower() in AUSENTE_TOKENS or limpo.lower().startswith("sob consulta"):
        return None
    if PRECO_RE.fullmatch(limpo):
        return Decimal(limpo.replace(".", "").replace(",", "."))
    if PRECO_PONTO_RE.fullmatch(limpo):
        return Decimal(limpo.replace(".", ""))
    logger.warning("Token monetário não reconhecido: %r", bruto)
    return None


def _slug_arquivo(caminho: Path) -> str:
    return str(caminho.resolve())


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as handle:
        for bloco in iter(lambda: handle.read(8192), b""):
            digest.update(bloco)
    return digest.hexdigest()


def extrair_metadados(doc: fitz.Document, caminho: Path) -> PDFMetadata:
    """Metadados lidos da capa e das condições gerais (determinístico)."""
    texto = "\n".join(p.get_text() for p in doc)
    linhas = [linha.strip() for linha in texto.splitlines() if linha.strip()]

    def primeira_regex(padrao: str, default: str = "") -> str:
        match = re.search(padrao, texto, flags=re.IGNORECASE)
        return match.group(1).strip() if match else default

    vigencia_raw = primeira_regex(r"vigência a partir de\s+(\d{2}/\d{2}/\d{4})")
    try:
        vigencia = datetime.strptime(vigencia_raw, "%d/%m/%Y").date()
    except ValueError:
        logger.error("Vigência não encontrada no PDF; usando 2027-01-04 do case")
        vigencia = datetime(2027, 1, 4).date()

    fornecedor = linhas[0] if linhas else "Oficina Modelo Móveis"
    titulo = primeira_regex(r"(TABELA DE PREÇOS Nº\s*\d+)", "TABELA DE PREÇOS Nº 27")
    numero = primeira_regex(r"TABELA DE PREÇOS Nº\s*(\d+)", "27")
    substitui = primeira_regex(r"Substitui a tabela nº\s*(\d+)", "")

    inicio = next((i for i, linha in enumerate(linhas) if "condições gerais" in linha.lower()), None)
    fim = next((i for i, linha in enumerate(linhas) if "grades de tecido" in linha.lower()), None)
    condicoes: list[str] = []
    if inicio is not None and fim is not None:
        condicoes = [linha for linha in linhas[inicio + 1 : fim] if re.match(r"^\d+\.\s", linha)]

    paginas_imagem = [i + 1 for i, page in enumerate(doc) if not page.get_text().strip()]

    return PDFMetadata(
        fornecedor=fornecedor,
        titulo=titulo.upper(),
        numero_tabela=f"nº {numero}",
        vigencia_inicio=vigencia,
        substitui=f"nº {substitui}" if substitui else None,
        ipi_pdf_pct=Decimal(primeira_regex(r"IPI de\s+(\d+)\s*%", "5")),
        regra_com_pct=Decimal(primeira_regex(r"Grade 1 e somar\s+(\d+)\s*%", "8")),
        condicoes_gerais=condicoes,
        arquivo_origem=_slug_arquivo(caminho),
        total_paginas=doc.page_count,
        paginas_imagem=paginas_imagem,
        sha256_arquivo=_sha256(caminho),
    )


def _eh_rodape(line: str) -> bool:
    normalizado = line.strip().lower()
    return any(normalizado.startswith(p) for p in RODAPE_PREFIXOS)


def _linhas_pagina(page: fitz.Page) -> list[str]:
    return [linha.strip() for linha in page.get_text().splitlines() if linha.strip()]


def parse_paginas_estofados(doc: fitz.Document, paginas: list[int]) -> list[PriceRecord]:
    """Parse determinístico das páginas 2 e 3 (tabela de estofados)."""
    registros: list[PriceRecord] = []
    produto_atual = ""

    for numero in paginas:
        linhas = _linhas_pagina(doc[numero - 1])
        inicio = next((i for i, linha in enumerate(linhas) if linha.strip() == "Couro"), None)
        if inicio is None:
            logger.warning("Cabeçalho 'Couro' não encontrado na pág. %s", numero)
            continue
        cursor = inicio + 1
        while cursor < len(linhas):
            linha = linhas[cursor]
            match_codigo = CODIGO_RE.fullmatch(linha)
            if not match_codigo:
                cursor += 1
                continue

            codigo = match_codigo.group(1)
            cursor += 1
            pre_medida: list[str] = []
            medida = ""
            while cursor < len(linhas) and not MEDIDA_RE.search(linhas[cursor]):
                if CODIGO_RE.fullmatch(linhas[cursor]) or _eh_rodape(linhas[cursor]):
                    break
                pre_medida.append(linhas[cursor])
                cursor += 1
            if cursor >= len(linhas) or not MEDIDA_RE.search(linhas[cursor]):
                logger.warning("Medida não encontrada para %s (pág. %s)", codigo, numero)
                break
            medida = linhas[cursor]
            cursor += 1

            descricao = ""
            if len(pre_medida) >= 2:
                produto_atual = pre_medida[0]
                descricao = " ".join(pre_medida[1:-1])
                configuracao = pre_medida[-1]
            elif len(pre_medida) == 1:
                configuracao = pre_medida[0]
            else:
                configuracao = ""

            precos = linhas[cursor : cursor + len(GRAUS_ESTOFADO)]
            if len(precos) < len(GRAUS_ESTOFADO):
                logger.warning("Preços incompletos para %s (pág. %s)", codigo, numero)
                break
            cursor += len(GRAUS_ESTOFADO)

            for grau, bruto in zip(GRAUS_ESTOFADO, precos, strict=False):
                registros.append(
                    PriceRecord(
                        codigo=codigo,
                        produto=produto_atual,
                        variacao=grau,
                        valor_bruto_pdf=bruto,
                        preco_extraido_pdf=parse_valor_monetario(bruto),
                        pagina_origem=numero,
                        configuracao=configuracao or None,
                        medida_cm=medida,
                        observacao_extracao=descricao or None,
                        origem_extracao=OrigemExtracao.TEXTO_PDF,
                    )
                )
    return registros


def _separar_variacao_preco(linha: str) -> tuple[str, str | None]:
    partes = re.split(r"\.(?:\s+\.)+\s*", linha.strip(), maxsplit=1)
    variacao = partes[0].strip().rstrip("*").strip()
    preco = partes[1].strip() if len(partes) > 1 else ""
    return variacao, preco or None


def parse_pagina_moveis(doc: fitz.Document, pagina: int) -> list[PriceRecord]:
    """Parse determinístico da pág. 4 (mesas, cadeiras e aparadores)."""
    linhas = _linhas_pagina(doc[pagina - 1])
    inicio = next(
        (i for i, linha in enumerate(linhas) if "mesas, cadeiras e aparadores" in linha.lower()),
        None,
    )
    fim = next(
        (i for i, linha in enumerate(linhas) if "correções desta edição" in linha.lower()),
        len(linhas),
    )
    if inicio is None:
        return []

    registros: list[PriceRecord] = []
    produto_atual = ""
    codigo_atual = ""
    medida_atual = ""
    cabecalho_pendente: list[str] = []
    cursor = inicio + 1

    while cursor < fim:
        linha = linhas[cursor]
        match_codigo = CODIGO_LINHA_RE.match(linha)
        if match_codigo:
            if cabecalho_pendente:
                produto_atual = cabecalho_pendente[0]
                cabecalho_pendente = []
            codigo_atual = match_codigo.group(1)
            medida_atual = match_codigo.group(2).strip()
            cursor += 1
            continue

        variacao, preco = _separar_variacao_preco(linha)
        tem_variacao = "..." in linha or bool(re.search(r"\.\s+\.", linha))

        if tem_variacao and codigo_atual:
            bruto = preco
            dados_extras: dict[str, Any] = {}
            if bruto is None and cursor + 1 < fim:
                bruto = linhas[cursor + 1].strip()
                cursor += 1
            elif "*" in linha and cursor + 1 < fim:
                proxima = linhas[cursor + 1].strip()
                if PRECO_RE.search(proxima.replace("R$", "").strip()):
                    dados_extras["preco_promocional"] = proxima
                    dados_extras["preco_regular"] = bruto
                    bruto = f"{bruto} / {proxima}*"
                    cursor += 1

            registros.append(
                PriceRecord(
                    codigo=codigo_atual,
                    produto=produto_atual,
                    variacao=variacao,
                    valor_bruto_pdf=bruto or "",
                    preco_extraido_pdf=parse_valor_monetario(dados_extras.get("preco_regular", bruto or "")),
                    pagina_origem=pagina,
                    configuracao=medida_atual,
                    origem_extracao=OrigemExtracao.TEXTO_PDF,
                    dados_extras=dados_extras,
                )
            )
        elif not _eh_rodape(linha) and not re.match(r"^\d+\.\s", linha):
            if re.match(r"^\d{2}/\d{2}/\d{4}", linha):
                cursor += 1
                continue
            cabecalho_pendente.append(linha)
        cursor += 1

    return registros


def _carregar_fixture(caminho: Path) -> ExtracaoVisao:
    if not caminho.exists():
        raise FileNotFoundError(f"Fixture de visão não encontrado: {caminho}")
    return ExtracaoVisao.model_validate_json(caminho.read_text(encoding="utf-8"))


def extrair_com_visao(
    imagem: bytes,
    pagina: int,
    modelo: str,
    base_url: str,
    api_key: str,
    timeout: float,
) -> tuple[ExtracaoVisao, int]:
    """Chama Structured Outputs OpenAI-compatible para uma página-imagem."""
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover - dependência opcional
        raise RuntimeError("Instale 'openai' para habilitar a extração por visão") from exc

    inicio = time.perf_counter()
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)
    imagem_b64 = base64.b64encode(imagem).decode("ascii")
    prompt = (
        "Você é um extrator de tabela de preços. Transcreva TODAS as linhas da "
        "tabela desta página preservando exatamente os valores impressos em "
        "valor_bruto_pdf (incluindo '—' e 'sob consulta'). Use 'Grade 1'..'Grade 4' "
        "e 'Couro' como variações quando aplicável. Não invente, não corrija e não "
        "calcule nada. Quando houver dois preços na mesma célula, registre ambos em "
        "dados_extras (preco_regular e preco_promocional)."
    )
    resposta = client.beta.chat.completions.parse(
        model=modelo,
        messages=[
            {
                "role": "system",
                "content": "Extraia dados estritamente do documento. Nunca presuma valores.",
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{imagem_b64}",
                            "detail": "high",
                        },
                    },
                ],
            },
        ],
        response_format=ExtracaoVisao,
    )
    latencia = int((time.perf_counter() - inicio) * 1000)
    conteudo = resposta.choices[0].message.parsed
    if conteudo is None:
        raise RuntimeError("Modelo não retornou objeto estruturado válido")
    conteudo.pagina = pagina
    return conteudo, latencia


def _imagem_pagina(doc: fitz.Document, numero: int) -> bytes | None:
    pagina = doc[numero - 1]
    imagens = pagina.get_images(full=True)
    if not imagens:
        return None
    dados = doc.extract_image(imagens[0][0])
    return dados["image"]


def _registros_de_visao(
    extracao: ExtracaoVisao, pagina: int, origem: OrigemExtracao, confianca: float
) -> list[PriceRecord]:
    registros: list[PriceRecord] = []
    for item in extracao.registros:
        bruto = item.valor_bruto_pdf or str(item.dados_extras.get("preco_regular", ""))
        preco_extraido = parse_valor_monetario(str(item.dados_extras.get("preco_regular", bruto)))
        if preco_extraido is None and item.preco_extraido_pdf:
            preco_extraido = parse_valor_monetario(item.preco_extraido_pdf)
        registros.append(
            PriceRecord(
                codigo=item.codigo.strip(),
                produto=item.produto.strip(),
                variacao=item.variacao.strip(),
                valor_bruto_pdf=bruto,
                preco_extraido_pdf=preco_extraido,
                pagina_origem=pagina,
                origem_extracao=origem,
                confianca=confianca,
                dados_extras=item.dados_extras,
                observacao_extracao=extracao.observacoes or None,
            )
        )
    return registros


def extract_pdf(
    caminho_pdf: str | Path,
    *,
    fixture_dir: str | Path | None = None,
    usar_llm: bool = True,
    provedor: str = "openrouter",
    modelo: str = "google/gemini-2.5-flash",
    base_url: str = "https://openrouter.ai/api/v1",
    api_key: str | None = None,
    timeout: float = 60.0,
    custo_por_1k_tokens_usd: Decimal = Decimal("0.0005"),
    memory: Any | None = None,
) -> ExtractionResult:
    """Extrai todas as páginas do PDF e devolve registros rastreáveis."""
    caminho = Path(caminho_pdf)
    if not caminho.exists():
        raise FileNotFoundError(f"PDF não encontrado: {caminho}")

    inicio = time.perf_counter()
    fixture_root = Path(fixture_dir) if fixture_dir else caminho.parent
    avisos: list[str] = []
    latencia_vision: int | None = None
    modelo_usado: str | None = None
    provedor_usado: str | None = None
    cache_hits: list[int] = []

    if usar_llm and api_key:
        from .security import UrlGuard

        UrlGuard.validar(base_url)

    with fitz.open(caminho) as doc:
        metadata = extrair_metadados(doc, caminho)
        registros = parse_paginas_estofados(doc, [2, 3])
        registros.extend(parse_pagina_moveis(doc, 4))

        for numero in metadata.paginas_imagem:
            imagem = _imagem_pagina(doc, numero)
            if imagem is None:
                avisos.append(f"Pág. {numero}: imagem não localizada; nada extraído.")
                continue

            extracao: ExtracaoVisao | None = None
            chave_memoria = (
                memory.chave(metadata.sha256_arquivo, numero, modelo)
                if memory is not None and usar_llm and api_key
                else None
            )
            if chave_memoria:
                assert memory is not None
                sessao = memory.ler(chave_memoria)
                if sessao:
                    try:
                        extracao = ExtracaoVisao.model_validate(sessao)
                        extracao.pagina = numero
                        cache_hits.append(numero)
                        modelo_usado = modelo
                        provedor_usado = provedor
                        avisos.append(f"Pág. {numero}: sessão reaproveitada da memória (Redis/cache local).")
                        logger.info("Sessão multimodal reaproveitada na pág. %s", numero)
                    except ValueError:
                        extracao = None
                        avisos.append(f"Pág. {numero}: sessão em cache corrompida; descartada.")

            if extracao is None and usar_llm and api_key:
                try:
                    extracao, latencia_vision = extrair_com_visao(
                        imagem=imagem,
                        pagina=numero,
                        modelo=modelo,
                        base_url=base_url,
                        api_key=api_key,
                        timeout=timeout,
                    )
                    modelo_usado = modelo
                    provedor_usado = provedor
                    if chave_memoria:
                        assert memory is not None
                        memory.gravar(chave_memoria, extracao.model_dump(mode="json"))
                    logger.info("Visão estruturada concluída na pág. %s", numero)
                except Exception as exc:  # noqa: BLE001 - fallback explícito e auditado
                    avisos.append(
                        f"Falha de IA na pág. {numero} ({type(exc).__name__}: {exc}); "
                        "usando fixture revisada por humano."
                    )
                    logger.warning("Fallback de visão na pág. %s: %s", numero, exc)

            if extracao is None:
                fixture = fixture_root / "lancamentos_2027_fixture.json"
                try:
                    extracao = _carregar_fixture(fixture)
                    avisos.append(
                        f"Pág. {numero}: valores lidos de fixture revisada por humano "
                        "(sem chamada de IA). Origem registrada por linha."
                    )
                    logger.warning("Usando fixture de visão: %s", fixture)
                except (FileNotFoundError, ValueError) as exc:
                    avisos.append(f"Pág. {numero}: fixture indisponível ({exc}); linhas não extraídas.")
                    continue

            origem = OrigemExtracao.VISAO_LLM if modelo_usado else OrigemExtracao.FIXTURE_VISAO_REVISADA
            confianca = 0.95 if origem == OrigemExtracao.VISAO_LLM else 0.90
            registros.extend(_registros_de_visao(extracao, numero, origem, confianca))

    latencia_total = int((time.perf_counter() - inicio) * 1000)
    tokens_estimados = 1500 if latencia_vision is not None else 0
    custo = (custo_por_1k_tokens_usd * Decimal(tokens_estimados) / Decimal(1000)).quantize(
        Decimal("0.000001")
    )

    if not registros:
        avisos.append("Nenhum registro extraído; verifique o PDF e os fixtures.")

    resultado = ExtractionResult(
        metadata=metadata,
        registros=registros,
        avisos=avisos,
        modelo_vision=modelo_usado,
        provedor_vision=provedor_usado,
        latencia_vision_ms=latencia_vision,
        custo_estimado_usd=custo,
        paginas_cache_hit=cache_hits,
        finalizado_em=datetime.now(),
    )
    logger.info(
        "Extração concluída: %s registros, %s avisos, %s ms",
        len(registros),
        len(avisos),
        latencia_total,
    )
    return resultado


def salvar_fixture(resultado: ExtractionResult, caminho: str | Path) -> None:
    """Serializa o resultado da extração para uso offline/testes."""
    destino = Path(caminho)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        resultado.model_dump_json(indent=2, exclude={"iniciado_em"}),
        encoding="utf-8",
    )
