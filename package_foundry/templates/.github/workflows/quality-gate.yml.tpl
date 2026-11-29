name: CI jobs

on:
  workflow_call:

jobs:
  linting:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v7

      - name: Set up Python {{ supported_python_versions|last }}
        uses: actions/setup-python@v7
        with:
          python-version: "{{ supported_python_versions|last }}"

      - name: Install required packages
        run: pip install pre-commit

      - name: Run pre-commit hooks
        run: pre-commit run --all-files
  {% if has_migrations %}
  validate_migrations:
    name: Validate migrations
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v7

      - uses: actions/setup-python@v7
        with:
          python-version: '{{ supported_python_versions|last }}'

      - name: Install dependencies
        run: python -m pip install -U uv && uv sync{% for area, dependency_list in optional_dependencies.items() %} --extra {{ area }}{% endfor %}

      - name: Validate migration integrity
        run: uv run python manage.py makemigrations --check --dry-run{% endif %}

  tests:
    name: Python {% raw %}${{ matrix.python-version }}, ${{ matrix.label }}{% endraw %}
    runs-on: ubuntu-24.04
    strategy:
      matrix:
        # Every supported Python/Django combination, plus the additional test combinations
        include:{% for job in test_jobs %}
          - python-version: '{{ job.python }}'
            toxenv: {{ job.toxenv }}
            label: '{{ job.label }}'{% endfor %}

    steps:
      - uses: actions/checkout@v7
      - name: setup python
        uses: actions/setup-python@v7
        with:
          python-version: {% raw %}${{ matrix.python-version }}{% endraw %}
      - name: Install uv
        uses: astral-sh/setup-uv@v10.3.3
        with:
          # Matrix jobs that share a Python version need their own cache key, otherwise they race to save the same one
          cache-suffix: {% raw %}${{ github.ref_type }}-${{ matrix.toxenv }}{% endraw %}
      - name: Install tox
        run: uv pip install --system tox tox-uv
      - name: Run Tests
        env:
          TOXENV: {% raw %}${{ matrix.toxenv }}{% endraw %}
        run: tox
      - name: Upload coverage data
        uses: actions/upload-artifact@v7
        with:
          name: coverage-data-{% raw %}${{ matrix.python-version }}-${{ matrix.toxenv }}{% endraw %}
          path: '{% raw %}${{ github.workspace }}{% endraw %}/.coverage'
          include-hidden-files: true
          if-no-files-found: error

  coverage:
    name: Coverage
    runs-on: ubuntu-24.04
    needs: tests
    steps:
      - uses: actions/checkout@v7

      - uses: actions/setup-python@v7
        with:
          python-version: '{{ supported_python_versions|last }}'

      - name: Install dependencies
        run: python -m pip install --upgrade coverage[toml]

      - name: Download data
        uses: actions/download-artifact@v8
        with:
          path: {% raw %}${{ github.workspace }}{% endraw %}/coverage-reports
          pattern: coverage-data-*
          merge-multiple: false

      - name: Combine coverage and fail if it's <{{ min_coverage }}%
        run: |
          python -m coverage combine coverage-reports/*/.coverage
          python -m coverage xml
          python -m coverage html --skip-covered --skip-empty
          python -m coverage report --fail-under={{ min_coverage }}
          echo "## Coverage summary" >> $GITHUB_STEP_SUMMARY
          python -m coverage report --format=markdown >> $GITHUB_STEP_SUMMARY
