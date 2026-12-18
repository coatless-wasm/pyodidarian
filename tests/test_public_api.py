"""The public API must match the design spec's table exactly (names, parameters, defaults)."""

import dataclasses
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
    "bind": [
        ("path", "."),
        ("offline", None),
        ("upgrade", False),
        ("locked", False),
        ("clean", None),
    ],
    "reading_room": [
        ("path", "."),
        ("port", None),
        ("watch", False),
        ("block", True),
        ("open_browser", True),
    ],
    "reading_room_close": [("room", None)],
    "circulate_via_github": [("path", "."), ("overwrite", False)],
    "circulate_via_netlify": [("path", "."), ("overwrite", False)],
    "collection_mirror": [
        ("dest", EMPTY),
        ("packages", None),
        ("mode", "packages"),
        ("share_links", "off"),
        ("pyodide_version", None),
    ],
    "check_inventory": [("packages", None), ("path", ".")],
    "diagnose_collection": [("path", ".")],
    "clean_shelves": [("path", ".")],
    "pyodide_cache_info": [],
    "pyodide_cache_clear": [("versions", None)],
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
    assert pyodidarian.__version__ == "0.1.3"


@pytest.mark.parametrize(
    "name", ["BindResult", "ReadingRoom", "InventoryRow", "Diagnosis", "Problem", "CacheInfo"]
)
def test_return_types_are_frozen_dataclasses_with_their_own_repr(name: str) -> None:
    cls = getattr(pyodidarian, name)
    assert dataclasses.is_dataclass(cls) and cls.__dataclass_params__.frozen
    assert "__repr__" in cls.__dict__


def test_the_spec_fields() -> None:
    fields = {
        c: [f.name for f in dataclasses.fields(getattr(pyodidarian, c))]
        for c in ("BindResult", "InventoryRow")
    }
    assert fields["BindResult"] == ["output", "size_by_part", "packages", "offline", "lock_updated"]
    assert fields["InventoryRow"] == ["requirement", "status", "version", "detail"]
    assert {"url", "port"} <= {f.name for f in dataclasses.fields(pyodidarian.ReadingRoom)}
    assert callable(pyodidarian.ReadingRoom.close)
    assert isinstance(pyodidarian.Diagnosis.ok, property)
