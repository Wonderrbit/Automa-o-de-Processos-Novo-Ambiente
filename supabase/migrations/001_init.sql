-- Schema do case "Analista de IA e Automação de Processos | Novo Ambiente"
-- Aplicar no SQL Editor do Supabase (projeto conectado pela credencial "Supabase account 2").
-- Nenhuma credencial ou segredo está neste arquivo.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Execuções do pipeline
-- ---------------------------------------------------------------------------
create table if not exists public.pipeline_runs (
  id            bigint generated always as identity primary key,
  run_id        text not null unique,
  pdf_sha256    text not null,
  arquivo_pdf   text not null,
  modo          text not null check (modo in ('padrao', 'offline', 'fixture')),
  provedor_vision text not null default 'none',
  modelo_vision  text not null default 'none',
  latencia_total_ms integer not null default 0,
  custo_estimado_usd numeric(12, 6) not null default 0,
  contagens     jsonb not null default '{}'::jsonb,
  avisos        jsonb not null default '[]'::jsonb,
  iniciado_em   timestamptz not null default now(),
  finalizado_em timestamptz
);

create index if not exists idx_runs_run_id on public.pipeline_runs (run_id);
create index if not exists idx_runs_iniciado on public.pipeline_runs (iniciado_em desc);

-- ---------------------------------------------------------------------------
-- 2. Linhas de preço reconciliadas (rastreabilidade por linha)
-- ---------------------------------------------------------------------------
create table if not exists public.price_rows (
  id                  bigint generated always as identity primary key,
  run_id              text not null references public.pipeline_runs (run_id) on delete cascade,
  codigo              text not null,
  produto             text not null,
  variacao            text not null,
  valor_bruto_pdf     text not null,
  preco_extraido_pdf  numeric(14, 2),
  preco_reconciliado  numeric(14, 2),
  preco_base          numeric(14, 2),
  status_hitl         text not null check (status_hitl in ('VERDE', 'AMARELO', 'VERMELHO')),
  flags               text[] not null default '{}',
  motivo_alerta       text not null default '',
  alerta_fiscal_2027  boolean not null default true,
  pagina_origem       integer not null,
  vigencia_inicio     date,
  vigencia_fim        date,
  preco_pos_promocao  numeric(14, 2),
  origem_extracao     text not null,
  confianca           numeric(4, 3) not null default 1.000,
  criado_em           timestamptz not null default now(),
  constraint uq_price_rows_linha unique (run_id, codigo, variacao)
);

create index if not exists idx_price_rows_run on public.price_rows (run_id);
create index if not exists idx_price_rows_status on public.price_rows (status_hitl);
create index if not exists idx_price_rows_codigo on public.price_rows (codigo);
create index if not exists idx_price_rows_flags on public.price_rows using gin (flags);

-- ---------------------------------------------------------------------------
-- 3. Auditoria append-only com cadeia de hash (integridade)
-- ---------------------------------------------------------------------------
create table if not exists public.audit_events (
  id            bigint generated always as identity primary key,
  run_id        text not null,
  codigo        text not null,
  variacao      text not null,
  regra         text not null,
  valor_antes   text,
  valor_depois  text,
  justificativa text not null,
  pagina_origem integer not null,
  autor         text not null default 'reconciler.deterministico',
  prev_hash     text,
  hash          text not null,
  criado_em     timestamptz not null default now()
);

create or replace function public.fn_audit_hash_chain()
returns trigger
language plpgsql
as $$
begin
  new.prev_hash := (select hash from public.audit_events order by id desc limit 1);
  new.hash := md5(
    coalesce(new.prev_hash, '')
    || '|' || new.run_id
    || '|' || new.codigo
    || '|' || new.variacao
    || '|' || new.regra
    || '|' || coalesce(new.valor_antes, '')
    || '|' || coalesce(new.valor_depois, '')
    || '|' || new.justificativa
  );
  return new;
end;
$$;

drop trigger if exists trg_audit_hash_chain on public.audit_events;
create trigger trg_audit_hash_chain
  before insert on public.audit_events
  for each row execute function public.fn_audit_hash_chain();

create or replace function public.fn_audit_imutavel()
returns trigger
language plpgsql
as $$
begin
  raise exception 'audit_events é append-only: UPDATE/DELETE não permitidos';
end;
$$;

drop trigger if exists trg_audit_imutavel on public.audit_events;
create trigger trg_audit_imutavel
  before update or delete on public.audit_events
  for each row execute function public.fn_audit_imutavel();

create index if not exists idx_audit_run on public.audit_events (run_id);
create index if not exists idx_audit_hash on public.audit_events (hash);

-- ---------------------------------------------------------------------------
-- 4. Decisões humanas (HITL)
-- ---------------------------------------------------------------------------
create table if not exists public.hitl_decisions (
  id             uuid primary key default gen_random_uuid(),
  run_id         text not null,
  codigo         text not null,
  variacao       text not null,
  status_hitl    text not null check (status_hitl in ('VERDE', 'AMARELO', 'VERMELHO')),
  decisao        text not null check (decisao in ('APROVADO', 'REJEITADO', 'CORRIGIDO')),
  preco_aprovado numeric(14, 2),
  decidido_por   text not null,
  evidencia      jsonb not null default '{}'::jsonb,
  decidido_em    timestamptz not null default now()
);

create index if not exists idx_hitl_run on public.hitl_decisions (run_id);
create unique index if not exists idx_hitl_unico on public.hitl_decisions (run_id, codigo, variacao);

-- ---------------------------------------------------------------------------
-- 5. Observabilidade estruturada
-- ---------------------------------------------------------------------------
create table if not exists public.observability_events (
  id         bigint generated always as identity primary key,
  run_id     text not null,
  level      text not null check (level in ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')),
  event      text not null,
  node_name  text,
  message    text not null,
  payload    jsonb not null default '{}'::jsonb,
  criado_em  timestamptz not null default now()
);

create index if not exists idx_obs_run on public.observability_events (run_id);
create index if not exists idx_obs_level on public.observability_events (level);
create index if not exists idx_obs_tempo on public.observability_events (criado_em desc);

-- ---------------------------------------------------------------------------
-- 6. Sessões do LLM multimodal (metadados; estado vivo fica no Redis)
-- ---------------------------------------------------------------------------
create table if not exists public.llm_sessions (
  session_id  text primary key,
  run_id      text not null,
  provedor    text not null,
  modelo      text not null,
  pagina      integer not null,
  sha256_pdf  text not null,
  tokens_in   integer not null default 0,
  tokens_out  integer not null default 0,
  cache_hit   boolean not null default false,
  criado_em   timestamptz not null default now(),
  expira_em   timestamptz
);

create index if not exists idx_llm_sess_run on public.llm_sessions (run_id);

-- ---------------------------------------------------------------------------
-- 7. Guardrails / segurança
-- ---------------------------------------------------------------------------
create table if not exists public.guardrail_events (
  id        bigint generated always as identity primary key,
  run_id    text not null,
  regra     text not null,
  severidade text not null check (severidade in ('BAIXA', 'MEDIA', 'ALTA', 'CRITICA')),
  acao      text not null check (acao in ('BLOQUEADO', 'SANITIZADO', 'AVISADO')),
  detalhe   jsonb not null default '{}'::jsonb,
  criado_em timestamptz not null default now()
);

create index if not exists idx_guard_run on public.guardrail_events (run_id);

-- ---------------------------------------------------------------------------
-- 8. Views de leitura (observabilidade e fila HITL)
-- ---------------------------------------------------------------------------
create or replace view public.v_run_resumo with (security_invoker = true) as
select r.run_id, r.modo, r.iniciado_em, r.finalizado_em,
       r.contagens ->> 'total_linhas' as total_linhas,
       r.contagens ->> 'verde' as verde,
       r.contagens ->> 'amarelo' as amarelo,
       r.contagens ->> 'vermelho' as vermelho,
       (select count(*) from public.audit_events a where a.run_id = r.run_id) as eventos_auditoria,
       (select count(*) from public.hitl_decisions h where h.run_id = r.run_id) as decisoes_hitl
from public.pipeline_runs r;

create or replace view public.v_fila_hitl with (security_invoker = true) as
select p.run_id, p.codigo, p.variacao, p.status_hitl, p.flags,
       p.valor_bruto_pdf, p.preco_reconciliado, p.motivo_alerta,
       d.decisao, d.preco_aprovado, d.decidido_em
from public.price_rows p
left join public.hitl_decisions d
  on d.run_id = p.run_id and d.codigo = p.codigo and d.variacao = p.variacao
where p.status_hitl in ('AMARELO', 'VERMELHO');

create or replace view public.v_auditoria_cadeia with (security_invoker = true) as
select id, run_id, codigo, regra, valor_antes, valor_depois, prev_hash, hash, criado_em,
       case when prev_hash is null then 'Raiz'
            when prev_hash = lag(hash) over (order by id) then 'Íntegre'
            else 'RUPTURA' end as integridade
from public.audit_events;

-- ---------------------------------------------------------------------------
-- 9. RLS / menor privilégio (padrão = negação)
-- ---------------------------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array[
    'pipeline_runs', 'price_rows', 'audit_events', 'hitl_decisions',
    'observability_events', 'llm_sessions', 'guardrail_events'
  ] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists %I on public.%I', 'service_role_full_' || t, t);
    execute format(
      'create policy %I on public.%I for all to service_role using (true) with check (true)',
      'service_role_full_' || t, t
    );
    execute format('revoke all on public.%I from anon, authenticated', t);
  end loop;
end $$;

grant usage on schema public to service_role;
