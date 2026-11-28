"""Event-driven sync (WS-6, D-08, D-09): webhooks and the Mattermost websocket say which
items changed; the worker fetches their current state into the knowledge index. The
periodic crawls (D-11) still run and catch whatever the events missed."""
