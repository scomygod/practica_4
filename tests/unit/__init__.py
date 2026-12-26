import doctest

from app import servicios


def load_tests(loader, tests, pattern):
    """Permite que `python -m unittest` ejecute también los doctest."""
    tests.addTests(loader.discover(start_dir=__path__[0], pattern=pattern or "test*.py"))
    tests.addTests(doctest.DocTestSuite(servicios))
    return tests
