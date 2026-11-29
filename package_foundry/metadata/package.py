import dataclasses
import datetime

from package_foundry.metadata.author import PackageAuthor
from package_foundry.metadata.constants import LICENSE_MIT
from package_foundry.metadata.executables import ScriptExecutable
from package_foundry.metadata.maintainer import PackageMaintainer
from package_foundry.metadata.readme import ReadmeContent
from package_foundry.metadata.ruff_ignored_inspection import (
    RuffFilePatternIgnoredInspection,
    RuffIgnoredInspection,
)
from package_foundry.metadata.test_combination import TestCombination


@dataclasses.dataclass
class PackageMetadata:
    package_name: str
    licenser: str
    authors: list[PackageAuthor]
    maintainer: PackageMaintainer
    development_status: str
    readme_content: ReadmeContent
    claim: str
    has_migrations: bool
    dependencies: list[str]
    supported_django_versions: list[str]
    supported_python_versions: list[str]
    github_package_group: str
    min_coverage: float = 100.0
    license: str = LICENSE_MIT
    license_year: int = datetime.datetime.now(tz=datetime.UTC).year
    main_branch: str = "master"
    tests_require_django: bool = True
    test_settings_module: str = "settings"
    has_docs: bool = True
    github_package_name: str = None
    module_name: str | None = None
    optional_dependencies: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    ruff_ignore_list: list[RuffIgnoredInspection] = dataclasses.field(default_factory=list)
    ruff_file_based_ignore_list: list[RuffFilePatternIgnoredInspection] = dataclasses.field(default_factory=list)
    script_executables: list[ScriptExecutable] = dataclasses.field(default_factory=list)
    gitignore_list: list[str] = dataclasses.field(default_factory=list)
    additional_test_combinations: list[TestCombination] = dataclasses.field(default_factory=list)

    def __post_init__(self):
        if not self.module_name:
            self.module_name = self.package_name.replace("-", "_")
        if not self.github_package_name:
            self.github_package_name = self.package_name.replace("_", "-")
