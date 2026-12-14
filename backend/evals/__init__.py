"""Offline evaluation suites. Run from ``backend/``:

uv run python -m evals.preflight                # one cheap live call per model
uv run python -m evals.run_judge_calibration    # is the judge right?
uv run python -m evals.run_regression           # does the agent still behave?
"""
