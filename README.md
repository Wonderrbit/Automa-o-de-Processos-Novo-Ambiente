# Novo Ambiente — Extração de Tabelas de Preços com IA e Conferência Humana

Case prático de **Analista de IA e Automação de Processos** baseado no PDF fictício de fornecedor (*Oficina Modelo Móveis — Tabela de Preços nº 27*, vigência `04/01/2027`).

- **Entrada:** PDF mensal de fornecedor com layouts variados, erratas, itens sob consulta, lacunas e lançamentos.
- **Saída:** planilha padronizada (`.xlsx` / Google Sheets) com `produto`, `variação`, `preço`, trilha de auditoria, simulação de referência 2027 e fila de revisão humana (HITL).
- **Fonte da verdade:** fluxo ativo no n8n (`Novo Ambiente - Extracao Tabela Precos 2027`, 16 nós), complementado por protótipo local em Python para execução offline e testes.

## 1. Resumo Executivo (Planilha Auditada)

| Indicador | Valor | Observação |
| :--- | :--- | :--- |
| **Run ID** | `RUN-2026-12-19` | Rastreabilidade ponta a ponta |
| **Vigência da tabela** | `2027-01-04` | Cenário de transição da Reforma Tributária |
| **Total processado** | `104` SKUs/variações | `3_Catalogo_Padronizado` |
| **VERDE (aprovação direta)** | `96` (`92,3%`) | Sem flags críticas no catálogo |
| **AMARELO (fila HITL)** | `7` | `2` `PRECO_AUSENTE`, `2` `SOB_CONSULTA`, `1` `ERRATA_APLICADA`, `1` `DESCONTINUACAO`, `1` `PROMOCAO_VIGENCIA` |
| **VERMELHO (bloqueio crítico)** | `1` | `JAT-02` Grade 2 (`ANOMALIA_PRECO`: `1.389,00` vs. mediana `15.210`) |
| **Split Payment simulado (2027)** | `10,6%` | Estimativa: CBS `10,5%` + IBS teste `0,1%` |

## 2. Arquitetura de produção (n8n)

```mermaid
flowchart LR
  A["Tool Trigger<br/>email · nome · pacote · metodo · valor"] --> B["Google Drive<br/>buscar PDF"]
  B --> C["Google Drive<br/>download"]
  C --> D["AI Agent<br/>Agente Multimodal - Extrair tabela"]
  D --> M["Gemini 3.5 Flash Lite<br/>OpenRouter · temperature 0"]
  D --> R["Redis Chat Memory<br/>sessão por arquivo"]
  D --> P["Parser estruturado<br/>JSON"]
  D --> E["Regras determinísticas<br/>erratas · anomalias · HITL"]
  E --> F["Google Sheets<br/>criar planilha · 3 abas"]
  F --> G["Google Drive<br/>mover arquivo"]
  G --> H["Aba 1: Resumo Executivo"]
  G --> I["Aba 2: Fila Revisão HITL"]
  G --> J["Aba 3: Catálogo Padronizado"]
```

## 3. Onde Entra Cada Camada

- **IA (Extração Multimodal):** nó `AI Agent` com **Gemini via OpenRouter** (`temperature=0`, leitura de PDF binário e saída estruturada). Apenas transcreve/estrutura; não decide preço nem aplica regra de negócio.
- **Motor Determinístico (Regras e Auditoria):** aplica erratas (`CAM-01` Couro de `7.490,00` para `7.940,00` com auditoria `ERRATA_CAM01_COURO:7490>7940`), consolida vigência promocional (`ALE-65` Freijó*: `1.390,00` até `31/01/2027` e `1.650,00` após), sinaliza descontinuação (`QUA-45` Travertino em `31/03/2027`), preserva `valor_bruto_pdf` e detecta anomalias.
- **Conferência Humana (HITL):** abas `1_Resumo_Executivo`, `2_Fila_Revisao_HITL` (8 itens priorizados: 1 `VERMELHO` + 7 `AMARELO`) e `3_Catalogo_Padronizado`.
- **Memória e Observabilidade:** Redis Chat Memory por arquivo no fluxo ativo; Google Drive/Sheets como camada operacional.

## 4. Protótipo Local em Python (Complementar)

O diretório `src/` reproduz o pipeline em modo offline (`--offline --dry-run`) para validação e testes sem depender de credenciais:

- `src/extractor.py` — leitura do PDF (`PyMuPDF` + Structured Outputs)
- `src/reconciler.py` — erratas, anomalias, flags HITL e alerta fiscal
- `src/security.py` — validação estrita (`Pydantic`), guardrails e anti-SSRF
- `src/exporter.py` — geração de planilha multi-abas
- `src/pipeline.py` — orquestração CLI

## 5. Discovery e Governança (Resumo)

- **Stakeholders:** Compras/Comercial, Cadastro/Operações, Fiscal/Contabilidade, TI/Sistemas, fornecedor e lojistas.
- **KPIs:** reduzir tempo de conferência (~4 h → ≤ 15 min), 100% de cobertura das linhas, rastreabilidade do valor bruto e 0 anomalias publicadas sem aprovação.
- **RACI:** Responsável = Analista de IA/Automação | Aprovador = Gestor de Processos | Consultados = Comercial e Contabilidade.

## 6. Segurança e Aviso Fiscal

- Controles de defesa em profundidade documentados em `docs/seguranca-e-dados.md` (sem credenciais, URLs privadas ou segredos versionados).
- **Aviso fiscal:** os campos `cbs_2027_10_5_est`, `ibs_2027_0_1_est`, `split_payment_2027_total_est` e `liquido_caixa_2027_est` da planilha são **simulações de governança** sobre documento fictício e **não substituem** a apuração oficial da contabilidade/ERP.

## 7. Como Rodar e Validar

```bash
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m src.pipeline --offline --dry-run
python -m pytest -q
ruff check . && ruff format --check . && mypy src
