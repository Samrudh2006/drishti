"""Explicit -p entry point, loaded before pytest third-party entry points."""
from tests.comtypes_probe import install

install("early_plugin")
