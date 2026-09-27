"""pyodidarian: bundle Python files and packages into a static site that runs on Pyodide.

The public API mirrors webrarian's (R) one for one. This module re-exports it; the build,
preview, deploy, mirror and diagnostics functions join it as they land.
"""

from pyodidarian._version import __version__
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
from pyodidarian.packages import (
    CollectionPackages,
    acquire_package,
    collection_packages,
    withdraw_package,
)

__all__ = [
    "BuildError",
    "CollectionFiles",
    "CollectionPackages",
    "Config",
    "ConfigError",
    "EngineError",
    "FilesError",
    "HttpError",
    "LockError",
    "PyodidarianError",
    "ResolutionError",
    "__version__",
    "acquire_file",
    "acquire_package",
    "catalog",
    "collection_example",
    "collection_files",
    "collection_packages",
    "collection_root",
    "collection_settings",
    "is_collection",
    "settings_get",
    "settings_set",
    "withdraw_file",
    "withdraw_package",
]
