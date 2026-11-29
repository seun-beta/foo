"""The first version of each LLM prompt (D-75), as Python so a prompt can be built with
f-strings, ``str.format`` or Jinja before it goes to Langfuse.

Langfuse owns the prompts: ``scripts/seed_prompts.py`` creates the ones a fresh Langfuse
lacks from ``SEEDS`` and never overwrites one, so after an edit in Langfuse the text here
is only the starting point. Variables filled at run time are Langfuse's ``{{name}}``,
not Python's: build the text here, leave ``{{...}}`` for ``compile``.

``SEEDS`` maps each Langfuse prompt name to a ``str`` (text prompt) or a list of
messages (chat prompt).
"""

from __future__ import annotations

from foo_coworkers.llm_prompts import coworkers, mcp, security
from foo_coworkers.llm_prompts.types import Seed

SEEDS: dict[str, Seed] = {**coworkers.PROMPTS, **mcp.PROMPTS, **security.PROMPTS}
