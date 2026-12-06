scripts/bootstrap.sh                                                # ~15 min; starts Langfuse too and re-seeds prompts, datasets and the judge
uv run python -m evals run && uv run python -m evals run --live     # recreates the experiments for step 13 (a few minutes)
uv run python -m evals.demo                                         # smoke test; cleans up after itself