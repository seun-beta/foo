-- WS-2: audit log of every MCP tool call (D-15) and write keys so a repeated write
-- doesn't run twice (D-06, D-35).
create schema audit;

create table audit.tool_calls (
    id             bigserial primary key,
    at             timestamptz not null default now(),
    tool           text not null,
    user_id        text not null,
    username       text not null,
    channel_id     text not null,
    channel_type   text not null,
    team_id        text not null,
    bot_user_id    text not null,
    arguments      jsonb not null,
    outcome        text not null check (outcome in ('ok', 'refused', 'error')),
    detail         text not null default '',
    result_doc_ids text[] not null default '{}'
);
create index tool_calls_bot_at on audit.tool_calls (bot_user_id, at);
create index tool_calls_user_at on audit.tool_calls (user_id, at);

create table audit.write_keys (
    key        text primary key,
    tool       text not null,
    user_id    text not null,
    created_at timestamptz not null default now(),
    result     text  -- null while the write is still running
);
