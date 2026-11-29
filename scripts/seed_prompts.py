"""Create our LLM prompts in a fresh Langfuse (D-75) from ``foo_coworkers.llm_prompts``.

    uv run python scripts/seed_prompts.py

Langfuse owns the prompts: they are edited and versioned there. This script only creates a
prompt Langfuse doesn't have yet (version 1, labelled ``settings.prompts.label``) and
leaves every existing one alone, so it never overwrites an edit made in Langfuse.
"""

from __future__ import annotations

from typing import Any

from foo_coworkers.llm_prompts import SEEDS
from foo_coworkers.llm_prompts.types import Seed
from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings

SEED_TAG = "seed"  # on every prompt this script creates


def create_arguments(seed: Seed) -> dict[str, Any]:
    """``create_prompt``'s ``type`` and ``prompt`` for a seed, its texts stripped."""
    if isinstance(seed, str):
        return {"type": "text", "prompt": seed.strip()}
    return {"type": "chat", "prompt": [{"role": m["role"], "content": m["content"].strip()} for m in seed]}


def main() -> None:
    label = get_settings().prompts.label
    client = tracing.client()
    for name, seed in SEEDS.items():
        if client.api.prompts.list(name=name).data:
            print(f"kept     {name}")
            continue
        client.create_prompt(
            name=name,
            labels=[label],
            tags=[SEED_TAG],
            commit_message=f"seed from foo_coworkers.llm_prompts ({name})",
            **create_arguments(seed),
        )
        print(f"created  {name}")


if __name__ == "__main__":
    main()
