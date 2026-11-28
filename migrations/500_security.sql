-- WS-7: rate-limit counters (D-59), the links our tools returned and the citation checks
-- of the coworkers' replies (D-60), and the content classifier's cache (D-61, D-62).
create schema security;

-- Tool calls per subject in one period. `subject` is "user:<id>" or "coworker:<bot id>",
-- `period` is "minute" or "day", `period_start` the start of that minute or UTC day.
create table security.call_counts (
    subject      text not null,
    period       text not null check (period in ('minute', 'day')),
    period_start timestamptz not null,
    calls        integer not null,
    primary key (subject, period, period_start)
);

-- Every link the guard let through to a requester in a conversation (search results,
-- documents, ownership evidence, a filed ticket).
create table security.returned_links (
    id          bigserial primary key,
    at          timestamptz not null default now(),
    tool        text not null,
    bot_user_id text not null,
    user_id     text not null,
    channel_id  text not null,
    url         text not null
);
create index returned_links_conversation on security.returned_links (bot_user_id, user_id, channel_id, at);

-- One row per checked version of a coworker's reply. `flagged` holds the links that weren't
-- returned to the requester in that conversation (empty when every link checks out).
create table security.citation_checks (
    post_id        text not null,
    message_sha256 text not null,
    checked_at     timestamptz not null default now(),
    bot_user_id    text not null,
    user_id        text not null,
    channel_id     text not null,
    links          integer not null,
    flagged        text[] not null,
    primary key (post_id, message_sha256)
);

-- One LLM verdict per screened text and classifier. The key is the text's hash (a document's
-- search snippet and its full text are different texts, and an edit changes the hash) and
-- the classifier's version, "<model>/<hash of its prompts>", so a new prompt re-classifies.
create table security.classifications (
    text_sha256   text not null,
    classifier    text not null,
    doc_id        text not null,  -- where the text was first seen
    injection     boolean not null,
    sensitive     text not null,  -- "none" or a kind: credentials, salary, health, personal
    reason        text not null,
    classified_at timestamptz not null default now(),
    primary key (text_sha256, classifier)
);
