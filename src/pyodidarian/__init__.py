"""pyodidarian: bundle Python files and packages into a static site that runs on Pyodide.

The public API mirrors webrarian's (R) one for one: start a collection with ``catalog()``,
add to it with ``acquire_package()`` and ``acquire_file()``, build it with ``bind()``,
preview it with ``reading_room()`` and publish it with ``circulate_via_github()`` or
``circulate_via_netlify()``.
"""

from pyodidarian._version import __version__
from pyodidarian.bind import BindResult, bind
from pyodidarian.collection import (
    catalog,
    collection_example,
    collection_root,
    collection_settings,
    is_collection,
    settings_get,
    settings_set,
)
from pyodidarian.config import Config
from pyodidarian.deploy import circulate_via_github, circulate_via_netlify
from pyodidarian.errors import (
    BuildError,
    ConfigError,
    EngineError,
    FilesError,
    HttpError,
    LockError,
    PyodidarianError,
    ResolutionError,
)
from pyodidarian.files import CollectionFiles, acquire_file, collection_files, withdraw_file
from pyodidarian.inventory import (
    Diagnosis,
    InventoryRow,
    Problem,
    check_inventory,
    diagnose_collection,
)
from pyodidarian.maintenance import (
    CacheInfo,
    clean_shelves,
    pyodide_cache_clear,
    pyodide_cache_info,
)
from pyodidarian.mirror import collection_mirror
from pyodidarian.packages import (
    CollectionPackages,
    acquire_package,
    collection_packages,
    withdraw_package,
)
from pyodidarian.serve import ReadingRoom, reading_room, reading_room_close

__all__ = [
    "BindResult",
    "BuildError",
    "CacheInfo",
    "CollectionFiles",
    "CollectionPackages",
    "Config",
    "ConfigError",
    "Diagnosis",
    "EngineError",
    "FilesError",
    "HttpError",
    "InventoryRow",
    "LockError",
    "Problem",
    "PyodidarianError",
    "ReadingRoom",
    "ResolutionError",
    "__version__",
    "acquire_file",
    "acquire_package",
    "bind",
    "catalog",
    "check_inventory",
    "circulate_via_github",
    "circulate_via_netlify",
    "clean_shelves",
    "collection_example",
    "collection_files",
    "collection_mirror",
    "collection_packages",
    "collection_root",
    "collection_settings",
    "diagnose_collection",
    "is_collection",
    "pyodide_cache_clear",
    "pyodide_cache_info",
    "reading_room",
    "reading_room_close",
    "settings_get",
    "settings_set",
    "withdraw_file",
    "withdraw_package",
]
