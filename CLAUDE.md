# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Does

`package-foundry` is a CLI tool that renders Jinja2 templates to maintain consistent structure, configuration,
and best practices across multiple Python packages. Target packages create a `.package-foundry/metadata.py` file
describing their package, then run this tool to regenerate all boilerplate files (pyproject.toml, README.md, CI
workflows, etc.).

## Commands

```bash
# Install dependencies (uv includes the dev dependency group by default; uv.lock is not committed)
uv sync

# Lint and format
ruff format .
ruff check --fix .

# Run pre-commit hooks on all files
pre-commit run --all-files

# Run the tests
uv run pytest

# Build distribution
uv build
```

The tests in `tests/` render a throwaway package from a `metadata.py` written by the `package_dir` fixture
(`tests/conftest.py`) and check the rendered files. CI (`.github/workflows/quality-gate.yml`) runs pre-commit and the
tests.

## Architecture

```
package_foundry/
├── cli.py              # Typer CLI: render_templates, eject_template, run_tests, build_docs
├── metadata/           # Dataclass models for package configuration
│   ├── package.py      # PackageMetadata — central config object
│   ├── constants.py    # Supported Python/Django versions, license enums, dev deps
│   ├── test_combination.py  # TestCombination for additional_test_combinations
│   └── ...             # author, maintainer, readme, executables, ruff rules
└── templates/          # Jinja2 templates (.tpl files) rendered into target packages
    ├── pyproject.toml.tpl
    ├── .github/workflows/
    ├── docs/
    └── snippets/       # Reusable template blocks (badges, licenses, etc.)
```

**Template rendering flow** (`render_templates` command):

1. Load `PackageMetadata` from the target package's `.package-foundry/metadata.py`
2. Extract the current version from the target module's `__init__.py`
3. Build a Jinja2 environment with two template search paths: `.package-foundry/templates/` (project overrides)
   then `package_foundry/templates/` (defaults)
4. Render each template with the metadata as context, post-process whitespace, and write output files

**Versioning**: CalVer format `YY.MM.RELEASE` (e.g., `26.2.1`). Version is stored in
`package_foundry/__init__.py` and managed by hatchling.

## Code Style

- Line length: 120 characters (configured in `pyproject.toml` under `[tool.ruff]`)
- Ruff is the sole formatter and linter — no Black, no isort separately
- Python ≥ 3.13 required; ruff `target-version` is `py313` (matches the `requires-python` floor)
