# Python

## 1. Code

`src/run_experiment.py` is the entry point. The template is set up for
Rust, so replace `src/main.rs` with it in `.github/workflows/verify_experiment.yml`.
Use well-known libraries only.

## 2. Environment

The dependencies are in `pyproject.toml` and `uv.lock` (Python 3.12).

## 3. Run settings

The examples in `examples/execution/` other than `rust_on_runner.json`
are for Python.

## 4. Check against the specifications

There is no proof for Python. The verification has an LLM read the code
and judge whether it matches the specifications, so there is nothing to
do in this step.
