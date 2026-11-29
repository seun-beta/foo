"""The first version of each LLM prompt (D-75), as Python so it can be built with f-strings or
Jinja. Langfuse owns the prompts: ``setup prompts`` creates the ones it lacks and never overwrites
one, so after an edit there this is only the starting point. Run-time variables are Langfuse's
``{{name}}``. ``SEEDS``: Langfuse prompt name -> text (text prompt) or messages (chat prompt).
"""

from __future__ import annotations

from foo_coworkers.llm_prompts import coworkers, mcp, security
from foo_coworkers.llm_prompts.types import Seed

SEEDS: dict[str, Seed] = {**coworkers.PROMPTS, **mcp.PROMPTS, **security.PROMPTS}
