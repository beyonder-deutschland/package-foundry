import tomllib
from pathlib import Path

import pytest

from package_foundry import cli

DOCS_FILES = ["docs/conf.py", "docs/Makefile", "docs/make.bat", ".readthedocs.yaml"]


def read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("docs/conf.py.tpl", True),
        ("docs\\Makefile.tpl", True),
        (".readthedocs.yaml.tpl", True),
        ("pyproject.toml.tpl", False),
        ("snippets/links.tpl", False),
    ],
)
def test_is_docs_template(template, expected):
    assert cli.is_docs_template(template) is expected


def test_get_license_expression():
    assert cli.get_license_expression(license_key="MIT") == "MIT"
    assert cli.get_license_expression(license_key="GPL") == "GPL-3.0-or-later"


def test_get_license_expression_unknown_license():
    with pytest.raises(RuntimeError, match='Unknown license "BSD"'):
        cli.get_license_expression(license_key="BSD")


def test_render_with_docs(package_dir):
    package_dir()

    cli.render_templates()

    for path in DOCS_FILES:
        assert Path(path).exists(), path
    urls = tomllib.loads(read("pyproject.toml"))["project"]["urls"]
    assert urls["Documentation"] == "https://pony-express.readthedocs.io/en/latest/index.html"
    assert urls["Changelog"] == "https://pony-express.readthedocs.io/en/latest/features/changelog.html"
    readme = read("README.md")
    assert "Documentation Status" in readme
    assert "Full documentation" in readme
    assert "Publish to ReadTheDocs.io" in readme
    assert "## Update documentation" in read("CONTRIBUTING.md")


def test_render_without_docs(package_dir):
    package_dir(has_docs=False)

    cli.render_templates()

    for path in DOCS_FILES:
        assert not Path(path).exists(), path
    urls = tomllib.loads(read("pyproject.toml"))["project"]["urls"]
    assert urls["Documentation"] == "https://github.com/beyonder-deutschland/pony-express/blob/master/README.md"
    assert urls["Changelog"] == "https://github.com/beyonder-deutschland/pony-express/blob/master/CHANGES.md"
    readme = read("README.md")
    assert "readthedocs" not in readme.lower()
    contributing = read("CONTRIBUTING.md")
    assert "Update documentation" not in contributing
    assert "\n## Translation files" in contributing


def test_render_without_docs_keeps_existing_docs_files(package_dir):
    root = package_dir(has_docs=False)
    (root / "docs").mkdir()
    (root / "docs" / "conf.py").write_text("# hand-written\n", encoding="utf-8")

    cli.render_templates()

    assert read("docs/conf.py") == "# hand-written\n"


def test_render_without_docs_skips_local_docs_templates(package_dir):
    root = package_dir(has_docs=False)
    local_docs = root / ".package-foundry" / "templates" / "docs"
    local_docs.mkdir(parents=True)
    (local_docs / "index.rst.tpl").write_text("{{ package_name }}\n", encoding="utf-8")

    cli.render_templates()

    assert not Path("docs/index.rst").exists()


def test_render_without_docs_needs_no_read_the_docs_python_version(package_dir, mocker):
    # Without any Python version offered by Read the Docs, rendering aborts only with documentation
    mocker.patch.object(cli, "READTHEDOCS_PYTHON_VERSIONS", [])
    package_dir(has_docs=False)

    cli.render_templates()

    assert Path("pyproject.toml").exists()


def test_render_with_docs_needs_read_the_docs_python_version(package_dir, mocker):
    mocker.patch.object(cli, "READTHEDOCS_PYTHON_VERSIONS", [])
    package_dir()

    with pytest.raises(RuntimeError, match="READTHEDOCS_PYTHON_VERSIONS"):
        cli.render_templates()


@pytest.mark.parametrize(
    ("license_key", "expression", "license_text"),
    [("MIT", "MIT", "MIT License"), ("GPL", "GPL-3.0-or-later", "GNU GENERAL PUBLIC LICENSE")],
)
def test_render_license_metadata(package_dir, license_key, expression, license_text):
    package_dir(license=license_key)

    cli.render_templates()

    pyproject = tomllib.loads(read("pyproject.toml"))
    assert pyproject["project"]["license"] == expression
    assert pyproject["project"]["license-files"] == ["LICENSE.md"]
    assert not [classifier for classifier in pyproject["project"]["classifiers"] if classifier.startswith("License")]
    assert pyproject["build-system"]["requires"] == ["hatchling>=1.27"]
    assert license_text in read("LICENSE.md")


def test_render_default_test_settings_module(package_dir):
    package_dir()

    cli.render_templates()

    commands = tomllib.loads(read("pyproject.toml"))["tool"]["tox"]["env_run_base"]["commands"]
    assert commands[0][-3:] == ["--ds", "settings", "tests"]
    assert "pytest --ds settings tests" in read("CONTRIBUTING.md")


def test_render_custom_test_settings_module(package_dir):
    package_dir(test_settings_module="tests.settings")

    cli.render_templates()

    commands = tomllib.loads(read("pyproject.toml"))["tool"]["tox"]["env_run_base"]["commands"]
    assert commands[0][-3:] == ["--ds", "tests.settings", "tests"]
    contributing = read("CONTRIBUTING.md")
    assert "pytest --ds tests.settings tests" in contributing
    assert "coverage run -m pytest --ds tests.settings tests" in contributing


def test_render_test_settings_module_without_django(package_dir):
    package_dir(tests_require_django=False, test_settings_module="tests.settings")

    cli.render_templates()

    assert "--ds" not in read("CONTRIBUTING.md")


def test_run_tests_uses_test_settings_module(package_dir, mocker):
    package_dir(test_settings_module="tests.settings")
    call = mocker.patch.object(cli.subprocess, "call")

    cli.run_tests()

    assert call.call_args_list[-1].args[0] == "pytest --ds tests.settings tests"


def test_run_tests_leaves_metadata_dependencies_unchanged(package_dir, mocker):
    package_dir()
    mocker.patch.object(cli.subprocess, "call")

    cli.run_tests()

    assert cli.get_metadata().dependencies == []


def test_render_uv_cache_suffix_per_django_version(package_dir):
    package_dir()

    cli.render_templates()

    assert "cache-suffix: ${{ github.ref_type }}-${{ matrix.django-version }}" in read(
        ".github/workflows/quality-gate.yml"
    )
