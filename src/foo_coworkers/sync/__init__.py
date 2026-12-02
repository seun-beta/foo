"""Event-driven sync: webhooks and the Mattermost websocket say which
items changed; the worker fetches their current state into the knowledge index. The
periodic crawls still run and catch whatever the events missed."""
