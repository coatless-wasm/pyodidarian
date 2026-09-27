"""The public API must match the design spec's table exactly (names, parameters, defaults)."""

import inspect

import pytest

import pyodidarian

EMPTY = inspect.Parameter.empty

# name -> [(parameter, default)]; EMPTY means required. "**" marks **kwargs.
SPEC = {
    "catalog": [("path", "."), ("template", "minimal"), ("packages", None), ("detect", True)],
    "acquire_package": [("packages", EMPTY), ("path", "."), ("source", "prebuilt")],
    "withdraw_package": [("packages", EMPTY), ("path", ".")],
    "acquire_file": [("paths", EMPTY), ("path", ".")],
    "withdraw_file": [("paths", EMPTY), ("path", ".")],
    "collection_packages": [("path", ".")],
    "collection_files": [("path", ".")],
    "collection_settings": [("path", ".")],
    "settings_get": [("config", EMPTY), ("key", EMPTY), ("default", None)],
    "settings_set": [("path", "."), ("updates", None), ("**", EMPTY)],
    "collection_example": [("name", EMPTY), ("dest", None)],
    "collection_root": [("path", ".")],
    "is_collection": [("path", ".")],
}


@pytest.mark.parametrize("name", sorted(SPEC))
def test_signature_matches_the_spec(name: str) -> None:
    params = inspect.signature(getattr(pyodidarian, name)).parameters.values()
    got = [("**" if p.kind is p.VAR_KEYWORD else p.name, p.default) for p in params]
    assert got == SPEC[name]


def test_everything_in_all_is_importable() -> None:
    for name in pyodidarian.__all__:
        assert hasattr(pyodidarian, name), name
    assert set(SPEC) <= set(pyodidarian.__all__)


def test_version() -> None:
    assert pyodidarian.__version__ == "0.1.0"
