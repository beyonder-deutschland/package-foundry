import itertools
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from importlib import import_module
from os.path import basename
from pathlib import Path

import typer
from jinja2 import Environment, FileSystemLoader, select_autoescape

from package_foundry.metadata.constants import (
    DJANGO_PYTHON_COMPATIBILITY,
    LICENSE_EXPRESSIONS,
    LICENSE_GPL,
    READTHEDOCS_PYTHON_VERSIONS,
)
from package_foundry.metadata.package import PackageMetadata
from package_foundry.metadata.test_combination import TestCombination

BASE_PATH = Path(__file__).parent
TEMPLATE_PATH = BASE_PATH / "templates"

CONFIG_DIR = Path(".package-foundry")
LEGACY_CONFIG_DIR = Path(".ambient-package-update")
# Package and module names of the ambient-package-update distribution, mapped to their package-foundry counterparts
LEGACY_NAMES = {
    "ambient_package_update": "package_foundry",
    "ambient-package-update": "package-foundry",
}

# Templates that only make sense for a package with Sphinx documentation on Read the Docs
DOCS_TEMPLATE_DIR = "docs/"
DOCS_TEMPLATES = {".readthedocs.yaml.tpl"}

# A release version as tox factors and "==X.*" requirements accept it, e.g. "5" or "5.0" or "5.0.13"
RELEASE_VERSION_REGEX = re.compile(r"^\d+(\.\d+)*$")

# Matches a __version__ assignment the way hatch reads it: single or double quotes, any version string
VERSION_REGEX = re.compile(r"""^__version__\s*=\s*(["'])(?P<version>.+?)\1""", flags=re.MULTILINE)

app = typer.Typer()


@app.command()
def get_metadata() -> PackageMetadata:
    """
    Load and return the PackageMetadata instance from the target package's
    .package-foundry/metadata.py file.

    Packages still configured for ambient-package-update are pointed to the migrate command.
    """
    if not CONFIG_DIR.exists() and LEGACY_CONFIG_DIR.exists():
        raise RuntimeError(
            f'Found "{LEGACY_CONFIG_DIR}" from ambient-package-update. Run "package-foundry migrate" to move it to '
            f'"{CONFIG_DIR}".'
        )

    sys.path.append(f"./{CONFIG_DIR}")
    try:
        m = import_module("metadata")
    except ModuleNotFoundError as e:
        if e.name == "metadata":
            raise RuntimeError(f'Please create a directory "{CONFIG_DIR}" and add a "metadata.py".') from e
        if e.name and e.name.split(".")[0] in LEGACY_NAMES:
            raise RuntimeError(
                f'"{CONFIG_DIR / "metadata.py"}" imports from "{e.name}". Run "package-foundry migrate" to switch it '
                f'to "package_foundry".'
            ) from e
        raise
    finally:
        sys.path.pop()

    return m.METADATA


def get_unsupported_version_combinations(*, python_versions: list[str], django_versions: list[str]) -> list[tuple]:
    """
    Return the (python_version, django_version) pairs that Django does not support upstream.

    Both version sets have to be covered by DJANGO_PYTHON_COMPATIBILITY. A version the map
    does not know about aborts rendering, because either direction would otherwise degrade
    silently: an unmapped Django version yields no exclusions and renders a matrix whose
    dependencies cannot resolve, while an unmapped Python version is excluded everywhere and
    renders a matrix that quietly tests nothing.

    For the same reason, a Python version that none of the given Django versions supports
    aborts rendering: the package would advertise it while the matrix never runs it.
    """
    unmapped_django_versions = [version for version in django_versions if version not in DJANGO_PYTHON_COMPATIBILITY]
    known_python_versions = {
        version for compatible_versions in DJANGO_PYTHON_COMPATIBILITY.values() for version in compatible_versions
    }
    unmapped_python_versions = [version for version in python_versions if version not in known_python_versions]

    if unmapped_django_versions or unmapped_python_versions:
        unmapped = [f"Django {version}" for version in unmapped_django_versions] + [
            f"Python {version}" for version in unmapped_python_versions
        ]
        raise RuntimeError(
            f"{', '.join(unmapped)} missing from DJANGO_PYTHON_COMPATIBILITY. Add the version there so the "
            f"rendered CI matrix covers the supported combinations and excludes the unsupported ones."
        )

    untested_python_versions = []
    if django_versions:
        untested_python_versions = [
            python_version
            for python_version in python_versions
            if all(python_version not in DJANGO_PYTHON_COMPATIBILITY[version] for version in django_versions)
        ]
    if untested_python_versions:
        raise RuntimeError(
            f"Python {', '.join(untested_python_versions)} is not supported by any of the Django versions "
            f"{', '.join(django_versions)}, so the rendered CI matrix would never test it. Remove it from "
            f"supported_python_versions or add a Django version that supports it to supported_django_versions."
        )

    return [
        (python_version, django_version)
        for django_version in django_versions
        for python_version in python_versions
        if python_version not in DJANGO_PYTHON_COMPATIBILITY[django_version]
    ]


def get_tox_factor(*, name: str, version: str) -> str:
    """
    Return the tox factor for a package version, e.g. "djangocms50" for django-cms 5.0.

    tox environment names, and therefore factors, may only contain letters, digits and hyphens, and the hyphen
    separates the factors.
    """
    return re.sub(r"[^a-z0-9]", "", name.lower()) + version.replace(".", "")


def validate_test_combination(
    *,
    combination: TestCombination,
    python_versions: list[str],
    django_versions: list[str],
) -> None:
    """
    Abort rendering if an additional test combination asks for something the package cannot be tested with.

    Its Python and Django versions have to be supported by the package and by each other, so that every rendered
    job can install its dependencies. Every package needs at least one version, otherwise the combination would
    silently produce no job at all.
    """
    if not combination.python or not combination.django or not combination.packages:
        raise RuntimeError(
            f"The additional test combination {combination} needs at least one Python version, one Django version "
            f"and one package."
        )
    packages_without_versions = [name for name, versions in combination.packages.items() if not versions]
    if packages_without_versions:
        raise RuntimeError(
            f"The additional test combination {combination} lists no version for "
            f"{', '.join(packages_without_versions)}."
        )
    invalid_versions = [
        f"{name} {version}"
        for name, versions in combination.packages.items()
        for version in versions
        if not RELEASE_VERSION_REGEX.match(version)
    ]
    if invalid_versions:
        raise RuntimeError(
            f"The additional test combination {combination} lists {', '.join(invalid_versions)}. Use release "
            f'versions such as "5.0" or "5.0.13", pre-releases and other version formats are not supported.'
        )

    unsupported = [f"Python {version}" for version in combination.python if version not in python_versions] + [
        f"Django {version}" for version in combination.django if version not in django_versions
    ]
    if unsupported:
        raise RuntimeError(
            f"The additional test combination {combination} uses {', '.join(unsupported)}, which "
            f"supported_python_versions or supported_django_versions do not list. Add the version there or remove "
            f"it from the combination."
        )

    incompatible = [
        f"Python {python_version} with Django {django_version}"
        for python_version in combination.python
        for django_version in combination.django
        if python_version not in DJANGO_PYTHON_COMPATIBILITY[django_version]
    ]
    if incompatible:
        raise RuntimeError(
            f"The additional test combination {combination} asks for {', '.join(incompatible)}, which Django does "
            f"not support. Split the combination so that it only pairs compatible versions."
        )


def get_test_environments(
    *,
    python_versions: list[str],
    django_versions: list[str],
    unsupported_version_combinations: list[tuple],
    additional_test_combinations: list[TestCombination],
    dependencies: list[str],
) -> tuple[list[dict], list[dict]]:
    """
    Return the tox environments and the CI test jobs.

    The base environments test every supported Django version. Each additional test combination adds environments
    that pin package versions on top, e.g. "django52-djangocms50".

    tox first installs the package with the newest dependencies, which fit the newest Django version. Each environment
    then installs its pinned versions together with the package's dependencies in one command, so the resolver moves
    every dependency to the newest release that fits the pins, e.g. an older django CMS for an older Django version.
    Installing the pins alone would leave dependencies in place that require a newer Django.

    Each CI job is a Python version with a tox environment. The jobs are listed explicitly instead of as a product
    with exclusions, because GitHub merges an "include" entry into an existing job with the same Python and Django
    version instead of adding a job.
    """
    environments = {
        f"django{django_version.replace('.', '')}": {
            "name": f"django{django_version.replace('.', '')}",
            "label": f"django {django_version.replace('.', '')}",
            "requirements": [f"Django=={django_version}.*", *dependencies],
        }
        for django_version in django_versions
    }
    jobs = [
        {"python": python_version, "toxenv": f"django{django_version.replace('.', '')}"}
        for django_version in django_versions
        for python_version in python_versions
        if (python_version, django_version) not in unsupported_version_combinations
    ]

    for combination in additional_test_combinations:
        validate_test_combination(
            combination=combination,
            python_versions=python_versions,
            django_versions=django_versions,
        )
        package_versions = itertools.product(
            *[[(name, version) for version in versions] for name, versions in combination.packages.items()]
        )
        for pinned_packages, django_version in itertools.product(package_versions, combination.django):
            name = "-".join(
                [
                    f"django{django_version.replace('.', '')}",
                    *[get_tox_factor(name=package, version=version) for package, version in pinned_packages],
                ]
            )
            environments.setdefault(
                name,
                {
                    "name": name,
                    "label": ", ".join(
                        [
                            f"django {django_version.replace('.', '')}",
                            *[f"{package} {version}" for package, version in pinned_packages],
                        ]
                    ),
                    "requirements": [
                        f"Django=={django_version}.*",
                        *[f"{package}=={version}.*" for package, version in pinned_packages],
                        *dependencies,
                    ],
                },
            )
            for python_version in combination.python:
                job = {"python": python_version, "toxenv": name}
                if job not in jobs:
                    jobs.append(job)

    for job in jobs:
        job["label"] = environments[job["toxenv"]]["label"]
    return list(environments.values()), jobs


def get_readthedocs_python_version(*, python_versions: list[str]) -> str:
    """
    Return the newest of python_versions that Read the Docs offers as build.tools.python.

    Read the Docs adds new interpreters some time after their release, so the newest supported
    Python version is not necessarily available there yet.
    """
    available_versions = [version for version in python_versions if version in READTHEDOCS_PYTHON_VERSIONS]
    if not available_versions:
        raise RuntimeError(
            f"None of the Python versions {', '.join(python_versions)} is in READTHEDOCS_PYTHON_VERSIONS. Add the "
            f"versions Read the Docs offers as build.tools.python there."
        )
    return available_versions[-1]


def validate_dev_extra(*, optional_dependencies: dict[str, list[str]]) -> None:
    """
    Abort rendering if the "dev" extra is missing.

    The rendered CI, tox and Read the Docs configuration install the "dev" extra, so without it
    the package renders fine but its pipelines and documentation builds fail later.
    """
    if "dev" not in optional_dependencies:
        raise RuntimeError(
            'optional_dependencies has no "dev" extra. The rendered CI, tox and Read the Docs setup install it, '
            'so add e.g. optional_dependencies={"dev": [*DEV_DEPENDENCIES]} to the metadata.'
        )


def get_license_expression(*, license_key: str) -> str:
    """
    Return the SPDX license expression for the configured license, as PEP 639 expects it in pyproject.toml.

    Aborts rendering for an unknown license, since there is neither an expression nor a license file to render for it.
    """
    if license_key not in LICENSE_EXPRESSIONS:
        raise RuntimeError(
            f'Unknown license "{license_key}". Use one of the LICENSE_* constants: {", ".join(LICENSE_EXPRESSIONS)}.'
        )
    return LICENSE_EXPRESSIONS[license_key]


def is_docs_template(template: str) -> bool:
    """
    Return whether a template belongs to the Sphinx and Read the Docs setup that is skipped without documentation.
    """
    template = template.replace("\\", "/")
    return template.startswith(DOCS_TEMPLATE_DIR) or template in DOCS_TEMPLATES


def get_package_version(*, module_name: str) -> str | None:
    """
    Return the __version__ of the target package's module, or None if the module or the
    assignment doesn't exist.

    Accepts the same notation hatch reads the version from: single or double quotes, any version string.
    """
    init_file = Path.cwd() / module_name / "__init__.py"
    if not init_file.exists():
        return None
    match = VERSION_REGEX.search(init_file.read_text(encoding="utf-8"))
    return match["version"] if match else None


def create_rendered_file(*, template: Path | str, relative_target_path: Path | str) -> None:
    """
    Render a single Jinja2 template and write the result to relative_target_path.

    The Jinja2 environment searches .package-foundry/templates/ first, then the
    built-in templates directory, so local overrides take precedence. Template globals
    (version, current_year, license_label) are injected alongside the package metadata.
    Output is post-processed to collapse consecutive blank lines and ensure a single
    trailing newline.
    """
    metadata_dict = get_metadata().__dict__

    # Special case: We might want to set an explicit GitHub package name
    metadata_dict["github_package_name"] = metadata_dict["github_package_name"] or metadata_dict["package_name"]

    metadata_dict["unsupported_version_combinations"] = get_unsupported_version_combinations(
        python_versions=metadata_dict["supported_python_versions"],
        django_versions=metadata_dict["supported_django_versions"],
    )
    metadata_dict["tox_environments"], metadata_dict["test_jobs"] = get_test_environments(
        python_versions=metadata_dict["supported_python_versions"],
        django_versions=metadata_dict["supported_django_versions"],
        unsupported_version_combinations=metadata_dict["unsupported_version_combinations"],
        additional_test_combinations=metadata_dict["additional_test_combinations"],
        dependencies=metadata_dict["dependencies"],
    )
    # Only the Read the Docs configuration needs it, and a package without documentation may support no Python
    # version that Read the Docs offers
    if metadata_dict["has_docs"]:
        metadata_dict["readthedocs_python_version"] = get_readthedocs_python_version(
            python_versions=metadata_dict["supported_python_versions"],
        )
    metadata_dict["license_expression"] = get_license_expression(license_key=metadata_dict["license"])
    validate_dev_extra(optional_dependencies=metadata_dict["optional_dependencies"])

    env = Environment(
        loader=FileSystemLoader(
            [
                CONFIG_DIR / "templates",
                TEMPLATE_PATH,
            ]
        ),
        autoescape=select_autoescape(),
        keep_trailing_newline=True,
        lstrip_blocks=True,
    )

    j2_template = env.get_template(str(template).replace("\\", "/"))

    # The built-in templates don't use "version", but ejected or package-specific templates may.
    # On a new package the module doesn't exist before the first render, so "version" stays undefined then.
    version = get_package_version(module_name=metadata_dict["module_name"])
    if version:
        j2_template.globals["version"] = version

    j2_template.globals["current_year"] = datetime.now(tz=UTC).date().year
    # The built-in templates use license_expression. Ejected templates may still render the licence classifier.
    j2_template.globals["license_label"] = (
        "GNU General Public License (GPL)" if metadata_dict["license"] == LICENSE_GPL else "MIT License"
    )

    print(f"> Rendering template {basename(template)!r}...")
    rendered_string = j2_template.render(metadata_dict)

    # Post-processing: Remove multiple newlines
    rendered_string = re.sub(r"\n{2,}", "\n\n", rendered_string)

    # Post-processing: Ensure one newline at file end
    rendered_string = re.sub(r"\n{2}$", "\n", rendered_string)

    # Create missing directories
    relative_target_dir = os.path.dirname(relative_target_path)
    if relative_target_dir:
        os.makedirs(os.path.dirname(relative_target_path), exist_ok=True)

    with open(relative_target_path, "w") as f:
        f.write(rendered_string)

    abs_path = Path(relative_target_path).resolve()
    print(f'> Successfully rendered template "{abs_path}".')


def get_template_list(*, include_snippets: bool = False) -> list[str]:
    """
    Return relative template paths from the built-in templates directory.

    Snippets are excluded by default. Pass include_snippets=True to include them
    (used by eject_template to list all ejectable templates).
    """
    return [
        str(Path(Path(path).relative_to(TEMPLATE_PATH), file))
        for path, subdirs, files in os.walk(TEMPLATE_PATH)
        for file in files
        if include_snippets or "snippets" not in path
    ]


def get_local_template_list(*, include_snippets: bool = False) -> list[str]:
    """
    Return relative template paths from the target package's local template directory
    (.package-foundry/templates/).

    These are package-specific templates that have no built-in counterpart, such as
    extra documentation pages. Returns an empty list if the directory does not exist.
    Snippets are excluded by default.
    """
    local_template_path = CONFIG_DIR / "templates"
    if not local_template_path.exists():
        return []
    return [
        str(Path(Path(path).relative_to(local_template_path), file))
        for path, subdirs, files in os.walk(local_template_path)
        for file in files
        if include_snippets or "snippets" not in path
    ]


def setup_package_basics(metadata_dict: dict) -> None:
    """
    Create package folder and __init__.py with claim and version if they don't exist.
    Updates claim in existing __init__.py files.
    """
    module_name = metadata_dict["module_name"]
    module_path = Path.cwd() / module_name

    # Create module folder if it doesn't exist
    if not module_path.exists():
        print(f"> Creating module directory '{module_name}'...")
        module_path.mkdir(parents=True, exist_ok=True)

    # Check for __init__.py and create if missing
    init_file = module_path / "__init__.py"
    docstring = f'"""{metadata_dict["claim"]}"""'
    if not init_file.exists():
        print("> Creating __init__.py with claim and version...")
        init_file.write_text(f'{docstring}\n\n__version__ = "1.0.0"\n', encoding="utf-8")
    else:
        print("> Updating __init__.py claim...")
        content = init_file.read_text(encoding="utf-8")

        # Replace claim at the beginning (first docstring). A function as replacement keeps
        # backslashes in the claim literal instead of reading them as regex escapes.
        content = re.sub(r'^""".*?"""', lambda _: docstring, content, count=1, flags=re.DOTALL)

        # Add a version after the docstring only if there is no __version__ assignment at all
        if not VERSION_REGEX.search(content):
            content = re.sub(
                r'^(""".*?""")\s*',
                lambda match: f'{match[1]}\n\n__version__ = "1.0.0"\n',
                content,
                count=1,
                flags=re.DOTALL,
            )

        init_file.write_text(content, encoding="utf-8")


@app.command()
def render_templates():
    """
    Render all templates into the target package.

    Built-in templates and local package-specific templates are merged; if both define
    the same path, the local version takes precedence (handled by Jinja2's loader
    ordering). The LICENSE.md file is rendered separately as it is chosen conditionally
    based on the configured license type.

    Without documentation (has_docs=False), the docs/ templates and the Read the Docs
    configuration are skipped, built-in and local ones alike. Files they rendered before
    are left in place.
    """
    metadata_dict = get_metadata().__dict__

    # Collect all template files; local templates shadow built-in ones with the same path
    template_list = list(dict.fromkeys([*get_template_list(), *get_local_template_list()]))

    if not metadata_dict["has_docs"]:
        skipped_templates = [template for template in template_list if is_docs_template(template)]
        template_list = [template for template in template_list if template not in skipped_templates]
        for template in skipped_templates:
            print(f"> Skipping template {template!r} because has_docs is False...")

    for template in template_list:
        print(f"> Found template {template!r}...")

    print("Start rending distribution templates.")

    for template in template_list:
        create_rendered_file(
            template=template,
            relative_target_path=template.removesuffix(".tpl"),
        )

    # The licence file is conditional, so we have to render it separately
    create_rendered_file(
        template=f"snippets/licenses/{metadata_dict['license']}.md",
        relative_target_path="LICENSE.md",
    )

    # Package basics
    setup_package_basics(metadata_dict)

    print("Rendering finished.")


@app.command()
def build_docs(package_name: str):
    """
    Build Sphinx HTML documentation for the given package by running sphinx-build
    in its docs/ directory.
    """
    print(f'Building docs for package "{package_name}"')
    subprocess.call(f"cd ../{package_name} && sphinx-build docs/ docs/_build/html/", shell=True)


@app.command()
def run_tests():
    """
    Install the target package's dependencies and run its test suite with pytest.
    """
    print("Running tests")

    package_data = get_metadata()
    # A copy, so that adding the optional dependencies leaves the metadata unchanged
    dependency_list = [*package_data.dependencies]

    if package_data.optional_dependencies:
        for opt_dependency in package_data.optional_dependencies.values():
            dependency_list += opt_dependency

    dependency_list = " ".join(f'"{d}"' for d in dependency_list)
    subprocess.call(f"pip install {dependency_list}", shell=True)

    django_settings = f"--ds {package_data.test_settings_module} " if package_data.tests_require_django else ""
    subprocess.call(f"pytest {django_settings}tests", shell=True)


@app.command()
def eject_template():
    """
    Interactively copy a built-in template into .package-foundry/templates/ so
    the target package can customise it. Only built-in templates are listed; locally
    overridden templates are already present in that directory.
    """
    template_list = get_template_list(include_snippets=True)

    for i, template in enumerate(template_list, start=1):
        print(f"{i:>2}) {template}")

    template_no = typer.prompt("Choose template")
    template_no = int(template_no)

    if template_no > len(template_list):
        raise typer.Abort("Invalid template number")

    print(f"Ejecting template {template_list[template_no - 1]}")

    template = template_list[template_no - 1]

    contents = Path(TEMPLATE_PATH / template).read_text()

    output = CONFIG_DIR / "templates" / template
    os.makedirs(output.parent, exist_ok=True)
    output.write_text(contents)


@app.command()
def migrate():
    """
    Move the target package from ambient-package-update to package-foundry.

    Renames .ambient-package-update/ to .package-foundry/ and replaces the ambient-package-update
    package and module names in every file inside it, i.e. metadata.py and ejected templates.
    Running it again on an already migrated package only repeats the replacement, so an interrupted
    migration can be finished. Run render-templates afterwards so the rendered files pick up the new names.
    """
    if LEGACY_CONFIG_DIR.exists():
        if CONFIG_DIR.exists():
            typer.secho(
                f'Both "{LEGACY_CONFIG_DIR}" and "{CONFIG_DIR}" exist. Move the remaining files from '
                f'"{LEGACY_CONFIG_DIR}" to "{CONFIG_DIR}", delete it and run this command again.',
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=1)
        LEGACY_CONFIG_DIR.rename(CONFIG_DIR)
        print(f'> Renamed "{LEGACY_CONFIG_DIR}" to "{CONFIG_DIR}".')
    elif not CONFIG_DIR.exists():
        typer.secho(
            f'Neither "{CONFIG_DIR}" nor "{LEGACY_CONFIG_DIR}" found. Run this command from the package root.',
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)

    skipped_paths = []
    for path in sorted(CONFIG_DIR.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            content = path.read_text(encoding="utf-8", newline="")
        except UnicodeDecodeError:
            skipped_paths.append(path)
            continue
        migrated = content
        for legacy_name, name in LEGACY_NAMES.items():
            migrated = migrated.replace(legacy_name, name)
        if migrated != content:
            path.write_text(migrated, encoding="utf-8", newline="")
            print(f'> Updated "{path}".')

    for path in skipped_paths:
        typer.secho(
            f'> Skipped "{path}" because it is not UTF-8 encoded. Replace any '
            f"{' / '.join(LEGACY_NAMES)} in it by hand.",
            fg=typer.colors.YELLOW,
            err=True,
        )

    print('Migration finished. Run "package-foundry render-templates" to update the rendered files.')


if __name__ == "__main__":
    app()
