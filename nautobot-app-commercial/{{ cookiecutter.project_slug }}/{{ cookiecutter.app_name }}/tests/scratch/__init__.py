"""Throwaway tests that `invoke playwright --scratch` runs.

Git ignores every file in this directory except `.gitignore` and `__init__.py`. The pytest `testpaths`
setting leaves this package out, so a `pytest` run without a path argument does not collect it.
"""

import unittest


def load_tests(loader, tests, pattern):  # pylint: disable=unused-argument
    """Keep `nautobot-server test` from importing this pytest-only package."""
    return unittest.TestSuite()
