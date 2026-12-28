"""Unit test suite for OmniRTKSync."""

# Running as a package (`python -m unittest tests.test_x`, pytest), this is what
# the suite goes through first: the module below points HOME and HOST_HOME to a
# temporary folder before any test. With `unittest discover -s tests` this file
# is not imported, and the same module comes in as just another test.
from . import test_isolated_home  # noqa: F401
