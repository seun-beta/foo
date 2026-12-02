import json

from foo_coworkers.settings import get_settings
from foo_coworkers.setup.evals import rule_body


def test_dataset_items_have_unique_prefixed_ids() -> None:
    datasets = json.loads(get_settings().evals.datasets_file.read_text())
    ids = [item["id"] for name, items in datasets.items() for item in items]
    assert len(ids) == len(set(ids))  # ids are unique per Langfuse project
    assert all(item["id"].startswith(f"{name}.") for name, items in datasets.items() for item in items)


def test_rule_runs_the_judge_on_its_dataset_only() -> None:
    judge = json.loads(get_settings().evals.judge_file.read_text())
    evaluator = {"id": "e1", "variableMapping": judge["evaluator"]["variableMapping"]}
    body = rule_body(judge["rule"], "d1", evaluator)
    assert body["filter"][0] == {
        "type": "stringOptions",
        "column": "datasetId",
        "operator": "any of",
        "value": ["d1"],
    }
    assert {"type": "boolean", "column": "isExperimentItemRootSpan", "operator": "=", "value": True} in body[
        "filter"
    ]
    assert body["evaluatorAssignments"] == [
        {"evaluatorId": "e1", "variableMapping": evaluator["variableMapping"]}
    ]
