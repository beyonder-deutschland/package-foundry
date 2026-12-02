import tomllib
from pathlib import Path

import pytest
import yaml

from package_foundry import cli
from package_foundry.metadata.test_combination import TestCombination


def get_test_environments(*, python_versions, django_versions, additional_test_combinations=(), dependencies=()):
    return cli.get_test_environments(
        python_versions=python_versions,
        django_versions=django_versions,
        unsupported_version_combinations=cli.get_unsupported_version_combinations(
            python_versions=python_versions, django_versions=django_versions
        ),
        additional_test_combinations=list(additional_test_combinations),
        dependencies=list(dependencies),
    )


def load_test_jobs() -> list[dict]:
    workflow = yaml.safe_load(Path(".github/workflows/quality-gate.yml").read_text(encoding="utf-8"))
    return workflow["jobs"]["tests"]["strategy"]["matrix"]["include"]


@pytest.mark.parametrize(
    ("name", "version", "expected"),
    [
        ("django-cms", "5.0", "djangocms50"),
        ("djangorestframework", "3.16", "djangorestframework316"),
        ("Django_CMS", "5.1", "djangocms51"),
    ],
)
def test_get_tox_factor(name, version, expected):
    assert cli.get_tox_factor(name=name, version=version) == expected


def test_base_environments_skip_unsupported_combinations():
    environments, jobs = get_test_environments(python_versions=["3.11", "3.12"], django_versions=["5.2", "6.0"])

    assert environments == [
        {"name": "django52", "label": "django 52", "requirements": ["Django==5.2.*"]},
        {"name": "django60", "label": "django 60", "requirements": ["Django==6.0.*"]},
    ]
    # Django 6.0 does not support Python 3.11
    assert jobs == [
        {"python": "3.11", "toxenv": "django52", "label": "django 52"},
        {"python": "3.12", "toxenv": "django52", "label": "django 52"},
        {"python": "3.12", "toxenv": "django60", "label": "django 60"},
    ]


def test_additional_combination_adds_environments_and_jobs():
    environments, jobs = get_test_environments(
        python_versions=["3.12", "3.13"],
        django_versions=["5.2"],
        additional_test_combinations=[
            TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["5.0", "5.1"]}),
        ],
    )

    assert environments[1:] == [
        {
            "name": "django52-djangocms50",
            "label": "django 52, django-cms 5.0",
            "requirements": ["Django==5.2.*", "django-cms==5.0.*"],
        },
        {
            "name": "django52-djangocms51",
            "label": "django 52, django-cms 5.1",
            "requirements": ["Django==5.2.*", "django-cms==5.1.*"],
        },
    ]
    assert jobs[2:] == [
        {"python": "3.12", "toxenv": "django52-djangocms50", "label": "django 52, django-cms 5.0"},
        {"python": "3.12", "toxenv": "django52-djangocms51", "label": "django 52, django-cms 5.1"},
    ]


def test_additional_combination_combines_every_package_version():
    environments, _ = get_test_environments(
        python_versions=["3.12"],
        django_versions=["5.2", "6.0"],
        additional_test_combinations=[
            TestCombination(
                python=["3.12"],
                django=["5.2", "6.0"],
                packages={"django-cms": ["5.1"], "djangocms-versioning": ["2.4", "2.5"]},
            ),
        ],
    )

    assert [environment["name"] for environment in environments[2:]] == [
        "django52-djangocms51-djangocmsversioning24",
        "django60-djangocms51-djangocmsversioning24",
        "django52-djangocms51-djangocmsversioning25",
        "django60-djangocms51-djangocmsversioning25",
    ]
    assert environments[2]["requirements"] == ["Django==5.2.*", "django-cms==5.1.*", "djangocms-versioning==2.4.*"]


def test_environments_install_the_dependencies_with_the_pins():
    environments, _ = get_test_environments(
        python_versions=["3.12"],
        django_versions=["5.2"],
        additional_test_combinations=[
            TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["5.0"]}),
        ],
        dependencies=["django-cms>=4.1", "django-filer"],
    )

    assert [environment["requirements"] for environment in environments] == [
        ["Django==5.2.*", "django-cms>=4.1", "django-filer"],
        ["Django==5.2.*", "django-cms==5.0.*", "django-cms>=4.1", "django-filer"],
    ]


def test_overlapping_combinations_add_each_job_once():
    combination = TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["5.1"]})

    environments, jobs = get_test_environments(
        python_versions=["3.12"],
        django_versions=["5.2"],
        additional_test_combinations=[combination, combination],
    )

    assert [environment["name"] for environment in environments] == ["django52", "django52-djangocms51"]
    assert [job["toxenv"] for job in jobs] == ["django52", "django52-djangocms51"]


@pytest.mark.parametrize(
    ("combination", "message"),
    [
        (TestCombination(python=["3.11"], django=["5.2"], packages={"django-cms": ["5.1"]}), "uses Python 3.11"),
        (TestCombination(python=["3.12"], django=["4.2"], packages={"django-cms": ["4.1"]}), "uses Django 4.2"),
        (
            TestCombination(python=["3.15"], django=["5.2"], packages={"django-cms": ["5.1"]}),
            "asks for Python 3.15 with Django 5.2",
        ),
        (TestCombination(python=[], django=["5.2"], packages={"django-cms": ["5.1"]}), "needs at least one"),
        (TestCombination(python=["3.12"], django=["5.2"], packages={}), "needs at least one"),
        (TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": []}), "no version for django-cms"),
        (
            TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["5.1", "5.2rc1"]}),
            "lists django-cms 5.2rc1",
        ),
        (TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["main"]}), "lists django-cms main"),
    ],
)
def test_invalid_combination_aborts(combination, message):
    with pytest.raises(RuntimeError, match=message):
        get_test_environments(
            python_versions=["3.12", "3.15"],
            django_versions=["5.2", "6.1"],
            additional_test_combinations=[combination],
        )


def test_render_without_additional_combinations(package_dir):
    package_dir(supported_python_versions=["3.11", "3.12"], supported_django_versions=["5.2", "6.0"])

    cli.render_templates()

    assert load_test_jobs() == [
        {"python-version": "3.11", "toxenv": "django52", "label": "django 52"},
        {"python-version": "3.12", "toxenv": "django52", "label": "django 52"},
        {"python-version": "3.12", "toxenv": "django60", "label": "django 60"},
    ]
    tox = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["tool"]["tox"]
    assert tox["env_list"] == ["django52", "django60"]
    assert tox["env"]["django52"]["commands_pre"] == [
        ["uv", "pip", "install", "Django==5.2.*"],
        ["uv", "pip", "check"],
    ]


def test_render_with_additional_combination(package_dir):
    root = package_dir()
    metadata_file = root / ".package-foundry" / "metadata.py"
    metadata_file.write_text(
        metadata_file.read_text(encoding="utf-8").replace(
            "METADATA = PackageMetadata(",
            "from package_foundry.metadata.test_combination import TestCombination\n\n"
            "METADATA = PackageMetadata(\n"
            "    additional_test_combinations=[\n"
            '        TestCombination(python=["3.12"], django=["5.2"], packages={"django-cms": ["5.0"]}),\n'
            "    ],",
        ),
        encoding="utf-8",
    )

    cli.render_templates()

    assert {"python-version": "3.12", "toxenv": "django52-djangocms50", "label": "django 52, django-cms 5.0"} in (
        load_test_jobs()
    )
    tox = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["tool"]["tox"]
    assert tox["env_list"] == ["django52", "django52-djangocms50"]
    assert tox["env"]["django52-djangocms50"]["commands_pre"] == [
        ["uv", "pip", "install", "Django==5.2.*", "django-cms==5.0.*"],
        ["uv", "pip", "check"],
    ]
    workflow = Path(".github/workflows/quality-gate.yml").read_text(encoding="utf-8")
    assert "TOXENV: ${{ matrix.toxenv }}" in workflow
    assert "name: coverage-data-${{ matrix.python-version }}-${{ matrix.toxenv }}" in workflow
    assert "name: Python ${{ matrix.python-version }}, ${{ matrix.label }}" in workflow


def test_render_dependencies_with_quotes_in_tox_environments(package_dir):
    dependency = 'backports-zoneinfo; python_version < "3.9"'
    package_dir(dependencies=["django-cms>=4.1", dependency])

    cli.render_templates()

    tox = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["tool"]["tox"]
    assert tox["env"]["django52"]["commands_pre"][0] == [
        "uv",
        "pip",
        "install",
        "Django==5.2.*",
        "django-cms>=4.1",
        dependency,
    ]
