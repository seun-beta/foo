"""Load the eval datasets (``evals/datasets.json``) and the rubric judge (``evals/judge.json``)
into Langfuse, idempotently; runs on the host (the image has no ``evals/``).

Items are upserted by id. The judge is a decision-model evaluator on Jev plus the rule that runs
it on the agent dataset's experiments. Langfuse's public API can't add a TypeSafe connection, so
it is added through the web app's own API, logged in as the first-start admin. Without
``JEV_API_KEY`` the judge is left out: the evals' own checks still run."""

from __future__ import annotations

import json
from typing import Any

import httpx
from langfuse.api.commons.types.dataset_status import DatasetStatus

from foo_coworkers.observability import tracing
from foo_coworkers.settings import Settings, get_settings

JUDGE_ADAPTER = "typesafe"
# Called, not DatasetStatus.ACTIVE: the SDK's StrEnum shim types its members as str.
ACTIVE, ARCHIVED = DatasetStatus("ACTIVE"), DatasetStatus("ARCHIVED")


def load_datasets(settings: Settings) -> None:
    client = tracing.client()
    datasets: dict[str, list[dict[str, Any]]] = json.loads(settings.evals.datasets_file.read_text())
    for name, items in datasets.items():
        client.create_dataset(name=name)
        for item in items:
            client.create_dataset_item(
                dataset_name=name,
                id=item["id"],
                input=item["input"],
                expected_output=item["expected_output"],
                metadata=item["metadata"],
                status=ACTIVE,
            )
        # The file is the source: a case removed from it is archived (the runner skips those).
        kept = {item["id"] for item in items}
        removed = [
            old for old in client.get_dataset(name).items if old.id not in kept and old.status == ACTIVE
        ]
        for old in removed:
            client.create_dataset_item(dataset_name=name, id=old.id, input=old.input, status=ARCHIVED)
        print(f"dataset  {name}: {len(items)} items, {len(removed)} archived")


def add_judge_connection(settings: Settings) -> None:
    with httpx.Client(base_url=settings.langfuse_url, timeout=30) as web:
        csrf = web.get("/api/auth/csrf").json()["csrfToken"]
        login = {
            "csrfToken": csrf,
            "email": settings.langfuse_admin_email,
            "password": settings.langfuse_admin_password,
            "json": "true",
        }
        web.post("/api/auth/callback/credentials", data=login).raise_for_status()
        connection = {
            "projectId": settings.langfuse_project_id,
            "provider": JUDGE_ADAPTER,
            "adapter": JUDGE_ADAPTER,
            "secretKey": settings.jev_api_key,
            "withDefaultModels": True,
        }
        web.post("/api/trpc/llmApiKey.create?batch=1", json={"0": {"json": connection}}).raise_for_status()


def rule_body(rule: dict[str, Any], dataset_id: str, evaluator: dict[str, Any]) -> dict[str, Any]:
    on_dataset = {"type": "stringOptions", "column": "datasetId", "operator": "any of", "value": [dataset_id]}
    return {
        "name": rule["name"],
        "enabled": True,
        "sampling": rule["sampling"],
        "filter": [on_dataset, *rule["filter"]],
        "evaluatorAssignments": [
            {"evaluatorId": evaluator["id"], "variableMapping": evaluator["variableMapping"]}
        ],
    }


def add_judge(api: httpx.Client, settings: Settings) -> None:
    judge = json.loads(settings.evals.judge_file.read_text())
    connections = api.get("/llm-connections").json()["data"]
    if not any(connection["adapter"] == JUDGE_ADAPTER for connection in connections):
        add_judge_connection(settings)
    evaluators = {evaluator["name"]: evaluator for evaluator in api.get("/v2/evaluators").json()["data"]}
    evaluator = evaluators.get(judge["evaluator"]["name"])
    if evaluator is None:
        response = api.post("/v2/evaluators", json=judge["evaluator"])
        response.raise_for_status()
        evaluator = response.json()
    rules = {rule["name"] for rule in api.get("/v2/evaluation-rules").json()["data"]}
    if judge["rule"]["name"] not in rules:
        dataset = api.get(f"/v2/datasets/{judge['rule']['dataset']}").json()
        api.post(
            "/v2/evaluation-rules", json=rule_body(judge["rule"], dataset["id"], evaluator)
        ).raise_for_status()
    print(f"judge    {evaluator['name']} on {judge['rule']['dataset']} experiments")


async def load() -> None:
    settings = get_settings()
    load_datasets(settings)
    if not settings.jev_api_key:
        print("judge    left out: no JEV_API_KEY in .env")
        return
    auth = (settings.langfuse_public_key, settings.langfuse_secret_key)
    with httpx.Client(base_url=settings.langfuse_url + "/api/public", auth=auth, timeout=30) as api:
        add_judge(api, settings)
