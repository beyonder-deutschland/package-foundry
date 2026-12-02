import dataclasses


@dataclasses.dataclass
class TestCombination:
    """
    Test runs on top of the Python x Django matrix: every Python version with every Django version and every
    combination of the given package versions, e.g. packages={"django-cms": ["5.0", "5.1"]}.
    """

    # Keeps pytest from collecting this class as a test case where tests import it
    __test__ = False

    python: list[str]
    django: list[str]
    packages: dict[str, list[str]]
