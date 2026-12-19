# novo-ambiente-price-case

Case prático de **Analista de IA e Automação de Processos**: transformar uma
tabela de preços em PDF de 5 páginas (texto + imagem) em uma planilha `.xlsx`
padronizada, com governança, conferência humana (HITL), integração com n8n via
MCP e alerta da Reforma Tributária de 2027.

> Documento de origem: `data/Case_IA_Tabela_de_Precos_Exemplo.pdf` —
> **Tabela nº 27, vigência 04/01/2027**. Documento fictício criado para o case.

---

## 1. Resumo executivo

| Dimensão | O que foi entregue |
|---|---|
| **IA estruturada** | Página 5 (imagem, "Lançamentos 2027") lida por modelo multimodal com **Structured Outputs** validados por Pydantic. Falha ou sem chave → fixture revisada por humano, com aviso e origem registrada linha a linha. |
| **Regras determinísticas** | Páginas 2–4 parseadas por PyMuPDF + regex. Erratas da pág. 4 sobrescrevem o corpo; anomalias por grade/família; lacunas; vigência promocional; flag fiscal. Tudo auditável, sem IA. |
| **HITL** | Semáforo `VERDE` / `AMARELO` / `VERMELHO`. Vermelho bloqueia publicação; amarelo exige confirmação. Fila exportada em aba própria e enviada ao n8n. |
| **Governança fiscal** | `ALERTA_FISCAL_2027` em **todas** as 104 linhas: IBS/CBS, revisão do IPI, ZFM, Imposto Seletivo, cálculo por fora — **sem calcular imposto definitivo**. |
| **Banco e auditoria** | Supabase com 7 tabelas, RLS, views de observabilidade e `audit_events` append-only com cadeia de hash. Migration em `supabase/migrations/001_init.sql`. |
| **Memória multimodal** | Redis por `sha256(pdf):pagina:modelo` com TTL; fallback local avisado; metadados permanentes no Supabase. |
| **Segurança** | Pydantic strict + contrato Zod, HMAC opcional, allowlist anti-SSRF, path guard, PII redaction e prompt-injection guard. Ver `docs/seguranca-e-dados.md`. |
| **Fluxo autônomo no n8n** | Workflow ativo `Novo Ambiente - Extracao Tabela Precos 2027`: Tool Trigger → Google Drive (busca/download do PDF) → Agente Multimodal (Gemini via OpenRouter) + memória Redis + parser estruturado → regras determinísticas → Google Sheets com 3 abas. Export auditado em `n8n/workflow-agente-multimodal.live.json`. |
| **Demo resiliente** | `--dry-run`, `--offline`, `--sem-db` e `--sem-memoria` reproduzem o fluxo mesmo com n8n/Supabase/Redis fora. |

**Resultado da execução de referência:** 104 linhas · 90 VERDE · 13 AMARELO ·
1 VERMELHO · 1 errata aplicada · 1 anomalia · 2 preços ausentes · 2 "sob
consulta" · 1 descontinuação · 1 promoção · 7 lançamentos · 104 alertas fiscais.

---

## 2. Arquitetura — onde cada camada entra

```mermaid
flowchart LR
    A["PDF 5 páginas<br/>texto + imagem"] --> B["Ingestão<br/>PyMuPDF + SHA-256"]
    B --> C{"Texto nativo?"}
    C -- "Sim (págs. 2-4)" --> D["Parser determinístico<br/>regex + grades"]
    C -- "Não (pág. 5)" --> E["IA Estruturada<br/>OpenRouter/Gemini/OpenAI<br/>Pydantic Structured Outputs"]
    E -- "falha ou sem chave" --> F["Fixture revisada por humano<br/>aviso + origem explícita"]
    D --> G["Reconciliação determinística"]
    F --> G
    G --> G1["Erratas<br/>CAM-01 / QUA-45 / ALE-65"]
    G --> G2["Anomalias e lacunas<br/>JAT-02 / CAM-01 G4 / IPE-01 / ARD-160"]
    G --> G3["ALERTA_FISCAL_2027<br/>sem cálculo de imposto"]
    G1 --> H["HITL<br/>VERDE / AMARELO / VERMELHO"]
    G2 --> H
    G3 --> H
    E -. "sessão reaproveitada" .-> R["Redis<br/>memória multimodal"]
    H --> I["Exportação XLSX<br/>4 abas"]
    H --> S["Guardrails<br/>Pydantic strict + Zod"]
    S --> J["n8n via Webhook + MCP"]
    J --> DB["Supabase<br/>runs / linhas / auditoria / observabilidade"]
    J --> K["Slack aprovação<br/>Sheets fila<br/>Email resumo"]
    I --> L["Consolidação e publicação"]
    K --> L
    DB --> L
```

### Fronteiras de responsabilidade

| Camada | Arquivo | Faz | **Não faz** |
|---|---|---|---|
| Ingestão / IA | `src/extractor.py` | lê texto, rasteriza imagem, chama LLM com schema, registra latência/custo e origem | não corrige preço, não inventa valor |
| Regras | `src/reconciler.py` | aplica erratas, detecta outliers/monotonicidade, seta flags e vigências | não chama IA, não remove valor suspeito |
| Humano | `n8n/workflow-hitl-revisao.json` | aprova/rejeita no Slack, registra no Sheets | não altera o PDF |
| Fiscal | `src/reconciler.py` + aba `Regras_e_Vigencia` | sinaliza risco 2027 e mantém `preço base` rastreável | não calcula IBS/CBS/IPI definitivo |

**Rastreabilidade por linha:** `valor_bruto_pdf` (texto exato) →
`preco_extraido_pdf` (parse) → `preco_reconciliado` (após regras) →
`preco_base` (canônico exportado). Nenhuma linha perde o valor original.

---

## 3. Estrutura do repositório

```
.
├── README.md
├── docs/
│   ├── discovery-e-governanca.md
│   └── seguranca-e-dados.md
├── src/
│   ├── __init__.py
│   ├── models.py          # Pydantic: PriceRecord, PriceRow, StatusHITL, flags
│   ├── extractor.py       # PyMuPDF + Structured Outputs + fixture + cache Redis
│   ├── reconciler.py      # erratas, anomalias, HITL, alerta fiscal
│   ├── exporter.py        # XLSX com 4 abas
│   ├── n8n_bridge.py      # webhook client + payload + dry-run
│   ├── db.py              # Supabase REST: runs, linhas, auditoria, observabilidade
│   ├── memory.py          # memória de sessão Redis (com degradação segura)
│   ├── security.py        # guardrails, HMAC, allowlist, PII, injection
│   └── pipeline.py        # orquestrador CLI
├── contracts/
│   ├── payload.schema.ts  # Zod strict (contrato canônico do payload)
│   ├── validate.ts
│   └── package.json
├── supabase/migrations/001_init.sql
├── n8n/
│   ├── workflow-agente-multimodal.live.json       # export do workflow ativo (redacionado)
│   ├── workflow-agente-multimodal.proposta-inicial.sdk.js  # proposta Webhook/Supabase (nao adotada)
│   └── workflow-hitl-revisao.json                  # referencia historica (nao existe mais no n8n)
├── mcp/n8n-mcp-setup.md
├── tests/
│   ├── conftest.py
│   ├── test_reconciler.py
│   ├── test_pipeline.py
│   └── test_security.py
├── data/
│   ├── Case_IA_Tabela_de_Precos_Exemplo.pdf
│   ├── lancamentos_2027_fixture.json
│   └── extracao_pdf_fixture.json   # snapshot completo para testes/demo offline
├── output/.gitkeep
├── .env.example
├── requirements.txt
├── pyproject.toml
└── .gitignore
```

---

## 4. Comandos exatos

### 4.1 Local (Windows)

```powershell
cd "C:\Users\luizi\Automação de Processos  Novo Ambiente\novo-ambiente-price-case"
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env

# Demo 100% offline (sem IA e sem n8n) — recomendado para a entrevista
python -m src.pipeline --offline --dry-run

# Com IA estruturada (preencher LLM_API_KEY no .env)
python -m src.pipeline

# Disparar o n8n (preencher N8N_WEBHOOK_URL no .env)
python -m src.pipeline --offline --dispatch-n8n

# Reenviar payload salvo depois de uma queda
python -m src.n8n_bridge --payload output\n8n_payload_dry_run.json --webhook %N8N_WEBHOOK_URL%

# Plano B: sem Supabase/Redis (preencher .env apenas se quiser persistir)
python -m src.pipeline --offline --dry-run --sem-db --sem-memoria

# Contrato Zod (opcional, exige Node)
cd contracts && npm install && npm run validate -- ../output/n8n_payload.json && cd ..

# Testes e qualidade
python -m pytest -q
ruff check .
ruff format --check .
mypy src
```

Saída: `output/tabela_precos_padronizada.xlsx`,
`output/n8n_payload.json` e `output/n8n_payload_dry_run.json`.

### 4.2 n8n + MCP

A arquitetura real do n8n está documentada em `mcp/n8n-mcp-setup.md` §3.1 e
exportada (sem segredos) em `n8n/workflow-agente-multimodal.live.json`. O fluxo
ativo usa Tool Trigger + Google Drive + agente multimodal + Google Sheets;
o pipeline Python (`src/pipeline.py`) é o protótipo local complementar.

### 4.3 Publicar no GitHub

O repositório local já aponta para
`https://github.com/Wonderrbit/Automa-o-de-Processos-Novo-Ambiente.git`:

```powershell
git status
git add .
git commit -m "feat: pipeline de tabela de precos com IA, regras, HITL e alerta fiscal 2027"
git push -u origin main
```

Se o GitHub estiver com um commit inicial seu, faça
`git pull --rebase origin main` antes do push.

---

## 5. Roteiro da demo (20 minutos)

| Tempo | Ação | Fala-chave |
|---|---|---|
| 00–02 | Mostrar o PDF (págs. 1–5) e o objetivo | "Errata, anomalia e reforma tributária convivem no mesmo documento." |
| 02–05 | Abrir o diagrama Mermaid e a tabela de fronteiras | "IA só na imagem; regra é código; humano decide; fiscal só alerta." |
| 05–08 | `python -m src.pipeline --offline --dry-run` ao vivo | "Sem internet a demo continua; o aviso de fallback vai para a auditoria." |
| 08–12 | Passar por `src/reconciler.py` | "CAM-01: 7.490 → 7.940 com trilha. JAT-02: 1.389 mantido e bloqueado." |
| 12–15 | Abrir as 4 abas do XLSX | "A Fila_Conferencia_Humana só tem amarelo/vermelho e erratas aplicadas." |
| 15–18 | Disparar via MCP/n8n (ou mostrar o payload) | "Switch por status_hitl: vermelho bloqueia, amarelo vai para aprovação." |
| 18–20 | KPIs, RACI e próximos passos | "Verde/Amarelo/Vermelho com baseline e meta em `docs/discovery-e-governanca.md`." |

**Plano B (internet/n8n oscilando):** mostrar `output/n8n_payload_dry_run.json`
e reenviar com `python -m src.n8n_bridge --payload ... --webhook ...` quando
voltarem.

---

## 6. Disclaimer fiscal

Este repositório é uma **demonstração técnica de automação e governança de
dados**. Os preços e o documento são fictícios. A flag `ALERTA_FISCAL_2027`
existe para sinalizar que a transição IBS/CBS e a revisão do IPI em 2027
(exceções como ZFM, Imposto Seletivo, cálculo "por fora") exigem validação
**contábil e de ERP antes de qualquer cálculo de tributo**. O pipeline
**não calcula imposto definitivo**, não substitui consultoria tributária e não
deve ser usado como base para emissão fiscal sem revisão de profissional
habilitado. O IPI de 5% mencionado no PDF é apenas metadado rastreável.
