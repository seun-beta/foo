-- WS-1 knowledge layer: the index, ACL principals and memberships, the ownership
-- graph and crawl health (D-07, D-11 to D-14).
create schema knowledge;

-- One row per indexed item: a BookStack page, a Redmine issue, a Gitea file or pull
-- request, a Mattermost thread. `visibility` holds principals (D-12), never users.
create table knowledge.documents (
    doc_id text primary key,
    source text not null,
    container text not null,
    url text not null,
    title text not null,
    body text not null,
    updated_at timestamptz not null,
    owner text,
    visibility text[] not null,
    stale boolean not null default false,
    stale_reason text,
    inbound_links integer not null default 0,
    indexed_at timestamptz not null default now()
);
create index documents_visibility on knowledge.documents using gin (visibility);
create index documents_url on knowledge.documents (url);

-- Chunks for hybrid search. Exact vector search: no ANN index at this size.
create table knowledge.chunks (
    doc_id text not null references knowledge.documents on delete cascade,
    n integer not null,
    text text not null,
    tsv tsvector generated always as (to_tsvector('english', text)) stored,
    embedding vector(384) not null,
    primary key (doc_id, n)
);
create index chunks_tsv on knowledge.chunks using gin (tsv);

-- Chat threads that link an indexed item. `disputes` = the thread says it's wrong.
create table knowledge.links (
    from_doc text not null references knowledge.documents on delete cascade,
    to_doc text not null references knowledge.documents on delete cascade,
    disputes boolean not null,
    primary key (from_doc, to_doc)
);
create index links_to_doc on knowledge.links (to_doc);

-- Person -> principal, from the identity crawl. Replaced per source on each crawl.
create table knowledge.memberships (
    username text not null,
    principal text not null,
    primary key (username, principal)
);
create index memberships_principal on knowledge.memberships (principal);

-- Groups that exist in a source (Gitea teams, Mattermost channels), used to tell
-- dissolved teams from real ones and to find a team's channel.
create table knowledge.groups (
    source text not null,
    name text not null,
    primary key (source, name)
);

-- Ownership evidence (D-13), rebuilt from the documents after every crawl.
create table knowledge.ownership_evidence (
    entity text not null,
    who text not null,
    kind text not null,
    url text not null,
    detail text not null,
    weight real not null,
    stale boolean not null,
    disputes boolean not null,
    visibility text[] not null,
    doc_id text not null references knowledge.documents on delete cascade
);
create index ownership_evidence_entity on knowledge.ownership_evidence (entity);

-- Crawl health: the last successful run per source is what counts (D-11).
create table knowledge.crawl_runs (
    id bigserial primary key,
    source text not null,
    kind text not null,
    started_at timestamptz not null,
    finished_at timestamptz,
    ok boolean,
    stats jsonb,
    error text
);
