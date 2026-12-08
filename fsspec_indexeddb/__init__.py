__version__ = "0.1.0"

from fsspec import register_implementation

from .fs import IndexedDBFileSystem

register_implementation("indexeddb", IndexedDBFileSystem)
