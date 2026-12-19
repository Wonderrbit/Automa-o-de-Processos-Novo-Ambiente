# Dados, memória e segurança — Novo Ambiente

## 1. Onde cada tecnologia entra

| Camada | Tecnologia | Função |
|---|---|---|
| Persistência | Supabase (credencial `Supabase account 2` no n8n) | `pipeline_runs`, `price_rows`, `audit_events`, `hitl_decisions`, `observability_events`, `llm_sessions`, `guardrail_events` |
| Memória de sessão | Redis (credencial `redis_cloudfy`) | Cache do resultado multimodal por `sha256(pdf):pagina:modelo`, TTL 24 h; degrada para cache local com aviso |
| Contrato de dados | Zod (`contracts/payload.schema.ts`) + Pydantic strict (`src/security.py`) | Validação rígida do payload HITL; runtime n8n usa validação embutida equivalente |
| Observabilidade | Supabase + logs estruturados | `v_run_resumo`, `v_fila_hitl`, `v_auditoria_cadeia`, eventos por nó |
| Auditoria | `audit_events` append-only + cadeia MD5 | UPDATE/DELETE bloqueados por trigger; hash encadeado validável na view |

> O n8n Cloud não permite `import` de pacotes nos Code nodes. Por isso o Zod
> vive como contrato TypeScript/CLI e o runtime Python usa Pydantic strict com
> as mesmas regras. Não é uma afirmação de que "Zod roda no n8n".

## 2. Banco de dados

Aplicar `supabase/migrations/001_init.sql` no **SQL Editor** do projeto novo.
A migration:

- cria 7 tabelas + 3 views com `security_invoker = true`;
- habilita RLS em todas, com policy exclusiva para `service_role` e
  `revoke all` de `anon`/`authenticated` nas tabelas-base;
- cria índices (incluindo GIN em `flags`) e chaves estrangeiras;
- impede UPDATE/DELETE em `audit_events` e calcula `prev_hash`/`hash` via trigger.

Credenciais ficam em `.env` local (`SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
`DATABASE_URL`, `DIRECT_URL`) — nunca no repositório. O`.env.example` traz
apenas placeholders.

## 3. Guardrails implementados

| Ameaça | Mitigação | Código |
|---|---|---|
| Payload malformado / field injection | `extra="forbid"`, `strict=True`, limites de tamanho e lista | `src/security.py` |
| Replay | janela temporal de 7 dias e timestamp no futuro rejeitado | `PayloadHITL.timestamp_recente` |
| Falsificação de webhook | HMAC-SHA256 opcional com `N8N_WEBHOOK_SECRET` | `validar_payload(..., segredo_hmac=...)` |
| Prompt injection no texto do PDF/LLM | regex de "ignore previous instructions", `system:`, etc. | `PromptInjectionGuard` |
| SQL injection | query parameters no Postgres; Supabase via REST/PostgREST; nenhuma concatenação de input do usuário em SQL | `src/db.py`, migration |
| SSRF | allowlist de `LLM_BASE_URL` | `UrlGuard` |
| Path traversal | resolução e checagem `is_relative_to` | `PathGuard` |
| Exposição de PII em logs | redaction de CPF/CNPJ/e-mail/telefone | `PIIGuard` |
| Alteração/apagamento de auditoria | trigger append-only + cadeia de hash | `001_init.sql` |
| Falha de IA mascarada | fallback explícito com `avisos`, `origem_extracao` e `confianca` | `src/extractor.py` |

Segurança é defesa em profundidade, não garantia absoluta. Nenhum sistema
está livre de vulnerabilidades; revisão contínua é necessária.

## 4. Como executar

```powershell
# 1) aplique a migration no SQL Editor do Supabase (projeto novo)
# 2) configure .env local com SUPABASE_URL/SUPABASE_SERVICE_KEY/REDIS_URL

python -m src.pipeline --offline --dry-run
python -m src.pipeline --offline --dispatch-n8n
python -m src.pipeline                       # com LLM multimodal + memória Redis
python -m src.pipeline --sem-db --sem-memoria  # modo mínimo para entrevista

cd contracts && npm install && npm run validate -- ../output/n8n_payload.json
python -m pytest -q
ruff check . && mypy src
```

`--sem-db` e `--sem-memoria` existem para o Plano B: se Supabase/Redis
oscilarem, o pipeline continua gerando XLSX e payload.
