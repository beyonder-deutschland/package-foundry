import importlib
import sys
from pathlib import Path

import pytest

METADATA_TEMPLATE = """
from package_foundry.metadata.author import PackageAuthor
from package_foundry.metadata.constants import DEV_DEPENDENCIES, DEPLOYMENT_STATUS_STABLE
from package_foundry.metadata.maintainer import PackageMaintainer
from package_foundry.metadata.package import PackageMetadata
from package_foundry.metadata.readme import ReadmeContent

METADATA = PackageMetadata(
    package_name="pony_express",
    github_package_group="beyonder-deutschland",
    licenser="Beyonder GmbH",
    development_status=DEPLOYMENT_STATUS_STABLE,
    claim="Delivers ponies.",
    authors=[PackageAuthor(name="Beyonder GmbH", email="hello@beyonder.eu")],
    maintainer=PackageMaintainer(name="Beyonder GmbH", url="https://beyonder.de/", email="hello@beyonder.eu"),
    readme_content=ReadmeContent(tagline="Ponies", content="Ponies."),
    has_migrations=False,
    optional_dependencies={{"dev": [*DEV_DEPENDENCIES]}},
    {fields}
)
"""

DEFAULT_FIELDS = {
    "dependencies": [],
    "supported_python_versions": ["3.12", "3.13"],
    "supported_django_versions": ["5.2"],
}


@pytest.fixture
def package_dir(tmp_path, monkeypatch):
    """
    Return a function that writes a .package-foundry/metadata.py into an empty package directory and
    changes into it. Keyword arguments override or add PackageMetadata fields.
    """
    monkeypatch.chdir(tmp_path)
    # The CLI imports metadata.py as the module "metadata" from the relative path ./.package-foundry. Both the
    # module and the finder for that path, which resolves it against the working directory of the first test, would
    # otherwise be reused across tests.
    monkeypatch.delitem(sys.modules, "metadata", raising=False)
    importlib.invalidate_caches()

    def write_metadata(**fields) -> Path:
        fields = {**DEFAULT_FIELDS, **fields}
        config_dir = tmp_path / ".package-foundry"
        config_dir.mkdir(exist_ok=True)
        rendered_fields = "\n    ".join(f"{name}={value!r}," for name, value in fields.items())
        (config_dir / "metadata.py").write_text(METADATA_TEMPLATE.format(fields=rendered_fields), encoding="utf-8")
        return tmp_path

    yield write_metadata

    sys.modules.pop("metadata", None)
    importlib.invalidate_caches()
