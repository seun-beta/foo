-- WS-3: the coworker registry (CoworkerRegistry) and scheduled runs.
create schema coworkers;

-- One row per provisioned coworker. Written by `python -m foo_coworkers.coworkers provision`.
create table coworkers.coworkers (
    name text primary key,               -- also the agent's bot username
    agent_id text not null unique,       -- Agents plugin agent id
    bot_user_id text not null unique,    -- Mattermost user id of the agent's bot
    owner text not null,                 -- username of the accountable human (D-15)
    scope jsonb not null,                -- contracts.Scope as lists
    updated_at timestamptz not null default now()
);

-- One row per scheduled report. The primary key stops a retry or a second scheduler
-- from posting the same period's report twice (D-06 unique key for writes).
create table coworkers.scheduled_runs (
    coworker text not null references coworkers.coworkers (name),
    run_key text not null,               -- the schedule period, e.g. "168h:2954"
    channel_id text not null,
    post_id text,                        -- null until the report is posted
    started_at timestamptz not null default now(),
    primary key (coworker, run_key)
);
