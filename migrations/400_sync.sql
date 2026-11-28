-- Event-driven sync (WS-6, D-08, D-09): what changed, as the receiver and the Mattermost
-- listener heard it. Events only name the item; the worker fetches its current state.
create schema sync;

create table sync.events (
    id bigserial primary key,
    source text not null,                 -- bookstack | redmine | gitea | mattermost
    item_type text not null,              -- page, book, issue, repo, pull, thread, ...
    item_id text not null,
    op text not null,                     -- what the source said happened (informational)
    received_at timestamptz not null default now(),
    status text not null default 'pending' check (status in ('pending', 'done', 'failed')),
    attempts int not null default 0,
    next_attempt_at timestamptz not null default now(),
    last_error text,
    processed_at timestamptz
);

create index events_pending on sync.events (next_attempt_at, received_at) where status = 'pending';
create index events_item on sync.events (source, item_type, item_id) where status = 'pending';

-- Where the Mattermost catch-up read up to.
create table sync.cursors (
    name text primary key,
    value timestamptz not null
);
