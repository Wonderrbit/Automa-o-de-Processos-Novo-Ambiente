# n8n via MCP — conexão, teste e fallback local

Este guia mostra como conectar a IDE ao n8n via MCP para **disparar, validar e
apresentar** o fluxo HITL ao vivo, e como sobreviver a uma queda de internet ou
do n8n durante a entrevista.

## 1. Pré-requisitos

- n8n (self-hosted ou Cloud) com a API habilitada.
- Chave de API: **Settings → n8n API → Create an API key** (escopo de leitura e
  execução de workflows).
- URL base da API, ex.: `http://localhost:5678/api/v1` ou
  `https://seu-n8n.exemplo.com/api/v1`.
- Pacote MCP compatível com a API do n8n (ex.: `n8n-mcp` via `npx`).

> Nunca colem a chave da API no repositório. Use `.env` (já no `.gitignore`).

## 1.1 Conexão MCP (Antigravity / n8n Cloud)

> Os valores reais de URL e token ficam **fora deste repositório**, apenas na
> configuração global da IDE. Use os placeholders abaixo como guia.

- Servidor MCP HTTP: `https://<SUA_INSTANCIA_N8N>/mcp-server/http`
- Arquivo: `~/.gemini/config/mcp_config.json` (compartilhado pela IDE, pelo app
  desktop e pela CLI `agy`).
- Entrada: `n8n-mcp`, tipo `http`, com header `Authorization: Bearer <token>`.
- O token fica **somente** nesse arquivo global — nunca no repositório, nunca no
  `.env`, nunca em logs. Após salvar, reinicie a IDE/`agy` para carregar as tools.

Verificação feita por JSON-RPC direto ao endpoint:
`initialize` → `notifications/initialized` → `tools/list` retornou **62 ferramentas**
(`search_workflows`, `get_workflow_details`, `execute_workflow`, etc.). O token de
MCP **não** autoriza a REST API (`GET /api/v1/workflows` → 401): use as ferramentas
MCP, não a API REST.

### Regra de ouro — não alterar os workflows do outro projeto

A instância contém **308 workflows** do projeto `iadocontador`. Até aqui só foram
usadas ferramentas de leitura (`search_workflows`, `get_instance_context`,
`search_projects`). Buscas por `HITL`, `Tabela de Preços`, `novo-ambiente` e
`price-case` retornaram **0 resultados**: o workflow deste case ainda não existe
na instância e deve ser **criado como novo**, sem tocar nos existentes.

Nunca chamar, em IDs que não sejam deste case: `update_workflow`,
`archive_workflow`, `publish_workflow`, `unpublish_workflow`,
`move_workflows_to_folder`, `restore_workflow_version`, `delete_agent`, etc.

## 2. Configurar o servidor MCP na IDE

Exemplo de bloco `mcpServers` (o arquivo muda conforme a IDE; em opencode ele
fica em `~/.config/opencode/opencode.json` ou `.opencode/opencode.json`):

```json
{
  "mcpServers": {
    "n8n": {
      "command": "npx",
      "args": ["-y", "n8n-mcp"],
      "environment": {
        "N8N_API_URL": "http://localhost:5678/api/v1",
        "N8N_API_KEY": "cole_sua_chave_aqui"
      }
    }
  }
}
```

Para o fluxo desta pasta, o mais importante é a URL do **Webhook** (não a URL
da API). Ela vai em `.env`:

```env
N8N_WEBHOOK_URL=https://<SUA_INSTANCIA_N8N>/webhook/tabela-precos-hitl
LLM_API_KEY=
LLM_PROVIDER=openrouter
LLM_MODEL=google/gemini-2.5-flash
LLM_BASE_URL=https://openrouter.ai/api/v1
```

## 3. Importar e configurar o workflow

1. No n8n: **Workflows → Import from file** → `n8n/workflow-hitl-revisao.json`.
2. Configure as credenciais dos nós:
   - `Vermelho - Aprovação Slack` e `Amarelo - Aprovação Slack`: Slack.
   - `Vermelho - Registrar auditoria` e `Amarelo - Fila Sheets`: Google Sheets
     (substitua `GOOGLE_SHEETS_ID` e crie as abas `Auditoria_Vermelho` e
     `Fila_Conferencia`).
   - `Email - Resumo ao time`: SMTP.
3. Ative o workflow e copie a **Production webhook URL**.
4. Cole essa URL em `N8N_WEBHOOK_URL` no `.env`.

O desenho do workflow é:

```
Webhook → Preparar itens → Switch(status_hitl)
  ├─ VERMELHO → Sheets(auditoria) → Slack(sendAndWait: bloqueia) ─┐
  ├─ AMARELO  → Sheets(fila)      → Slack(sendAndWait: confirma) ─┼→ Merge → Email → Consolidação → Respond
   └─ VERDE    → NoOp ─────────────────────────────────────────────┘
```

### 3.1 Workflow remoto criado via MCP (estado atual)

| Campo | Valor |
|---|---|
| Nome | `HITL - Revisão de Tabela de Preços 2027 (Novo Ambiente)` |
| ID | `<ID_DO_WORKFLOW>` (obtido na criação via MCP) |
| URL | `<URL_DO_WORKFLOW>` |
| Status | **inativo** (`active: false`) — ativar só depois de configurar Slack |
| Webhook produção | `<WEBHOOK_PRODUCAO>` |
| Webhook teste | `<WEBHOOK_TESTE>` |
| Nós | 16 (Webhook, Normalizar, **Supabase - Registrar run**, **Redis - Ler sessao multimodal**, Preparar itens, Switch, 2 filas Slack, Merge, Consolidação, **Redis - Salvar sessao**, **Supabase - Observabilidade**, Respond) |
| Projeto | pessoal (`<ID_DO_PROJETO>`) |
| Credenciais | `Supabase account 2` (supabaseApi) e `redis_cloudfy` (redis), anexadas por ID via MCP — sem segredos no repo |

Cadeia verificada via `get_workflow_details`:

```
Webhook → Normalizar → Supabase(run) → Redis(ler) → Preparar itens → Switch
  ├─ VERMELHO → Bloquear → Slack(aprovacao) ─┐
  ├─ AMARELO  → Confirmar → Slack(aprovacao) ├→ Merge → Consolidação → Redis(salvar) → Supabase(observabilidade) → Respond
  └─ VERDE    → NoOp ───────────────────────┘
```

Foi criado via `create_workflow_from_code` após `validate_workflow` e depois
atualizado apenas pelas operações `addNode`/`addConnection` nesse mesmo ID.
Nenhum dos workflows preexistentes foi alterado (um workflow de referência do
outro projeto manteve `updatedAt` inalterado, verificado via MCP).

> Antes de ativar: (1) aplicar `supabase/migrations/001_init.sql` no projeto
> Supabase novo, (2) configurar a credencial Slack. O arquivo
> `n8n/workflow-hitl-revisao.json` permanece como referência local com os nós
> de Sheets/Email para importação manual.

### 3.2 Workflow autônomo com agente multimodal (novo)

O fluxo HITL acima recebe JSON do pipeline Python. Para o case "recebe PDF todo
mês e roda sozinho", existe um **segundo workflow**, independente da IDE:

```
Webhook (PDF binário) → Agente Multimodal (Gemini via OpenRouter)
                         ├─ Memória de sessão Redis
                         └─ Parser estruturado (JSON)
   → Regras determinísticas (erratas/anomalias/HITL)
   → Supabase (registro da execução)
   → Separar linhas → Convert to File (XLSX)
   → Respond to Webhook (devolve o .xlsx)
```

| Campo | Valor |
|---|---|
| Nome | `Analise autonoma de tabela de precos PDF (IA multimodal)` |
| ID | `<ID_DO_WORKFLOW_AGENTE>` |
| Webhook produção | `<WEBHOOK_ANALISE>` |
| Webhook teste | `<WEBHOOK_ANALISE_TESTE>` |
| Status | **inativo** — ativar após validar o upload |
| Credenciais | `openrouter_cloudfy`, `redis_cloudfy`, `Supabase account 2` |
| Código-fonte | `n8n/workflow-agente-multimodal.sdk.js` (validado: 10 nós, 0 avisos) |

Envio do PDF (sem IDE, sem MCP):

```powershell
curl -X POST "<WEBHOOK_ANALISE_TESTE>" -F "data=@data/Case_IA_Tabela_de_Precos_Exemplo.pdf" -o output\tabela_precos_padronizada.xlsx
```

O agente usa `passthroughBinaryPdfs = true` (o Gemini lê o PDF nativamente) e
`temperature = 0` + parser estruturado. As regras de negócio continuam
**determinísticas**, em nó Code separado — a IA nunca corrige preço sozinha.

## 4. Testar via MCP (ao vivo na entrevista)

Com o servidor MCP conectado, peça à IDE (linguagem natural):

- "Liste os workflows do n8n e me diga o ID de `HITL - Revisão de Tabela de Preços 2027`."
- "Mostre os nós e conexões desse workflow."
- "Execute o workflow com o payload de `output/n8n_payload.json` e me traga o
  JSON de consolidação."
- "Me mostre a execução mais recente e os itens que ficaram pendentes."

Para validar sem depender da IDE:

```bash
# dispara o pipeline e envia ao webhook configurado no .env
python -m src.pipeline --offline --dispatch-n8n

# reenvia um payload já salvo (útil após ajustar as credenciais)
python -m src.n8n_bridge --payload output/n8n_payload.json --webhook http://localhost:5678/webhook/tabela-precos-hitl
```

Também é possível testar o webhook com `curl`:

```bash
curl -X POST "http://localhost:5678/webhook/tabela-precos-hitl" ^
  -H "Content-Type: application/json" ^
  --data-binary "@output/n8n_payload.json"
```

## 5. Fallback local (internet/n8n oscilando)

O pipeline foi desenhado para **nunca travar a demo**:

| Situação | Comando | Resultado |
|---|---|---|
| Sem chave de IA | `python -m src.pipeline --offline` | Pág. 5 lida do fixture revisado; aviso registrado na `Auditoria_Execucao` |
| IA falhou no meio da chamada | comando padrão | `except` explícito → fixture + aviso; `origem_extracao=fixture_visao_revisada` |
| n8n fora do ar | `python -m src.pipeline --offline --dispatch-n8n` | Payload salvo em `output/n8n_payload_dry_run.json` com `modo=fallback` |
| Quero só simular | `python -m src.pipeline --offline --dry-run` | Nenhuma chamada de rede; payload idêntico ao enviado |

Depois, quando o n8n voltar:

```bash
python -m src.n8n_bridge --payload output/n8n_payload_dry_run.json --webhook %N8N_WEBHOOK_URL%
```

## 6. Roteiro de fala para a demo (30 s)

> "A IA entra apenas na página-imagem, com Structured Outputs validados por
> Pydantic. Tudo o mais é regra determinística e auditável: erratas, anomalia
> do JAT-02 e vigência do ALE-65. O integrante humano entra no Slack via
> `sendAndWait`; o VERMELHO bloqueia. O alerta fiscal 2027 está em todas as
> linhas, mas não altera o preço base — imposto definitivo só com base legal.
> Se o n8n cair, o `--dry-run` deixa o payload pronto para reenvio."

## 7. Troubleshooting

- **`404` no webhook**: workflow não ativo, ou URL de teste em vez de
  production (ou vice-versa).
- **Node Slack não aparece como `sendAndWait`**: versão do n8n antiga;
  substitua por "Send message" + node Wait/Manual approval temporário.
- **Erro de credencial no Sheets**: confirme o `documentId` e o compartilhamento
  da planilha com a conta de serviço.
- **Payload com `Decimal`**: use sempre `build_payload()`; ela serializa Decimals
  e datas antes do `json.dumps`.
