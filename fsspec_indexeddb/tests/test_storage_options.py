import sys
from dataclasses import fields, is_dataclass

import fsspec
import pytest


def test_storage_options_describe_a_backend_without_connection_settings():
    cls = fsspec.get_filesystem_class("indexeddb")
    assert is_dataclass(cls.storage_options_type)
    assert fields(cls.storage_options_type) == ()


@pytest.mark.skipif(sys.platform == "emscripten", reason="native Python only")
def test_native_fallback_keeps_fsspec_storage_options():
    with pytest.warns(RuntimeWarning, match="isolated temporary local directory"):
        fs = fsspec.filesystem("indexeddb", use_listings_cache=False)
    try:
        assert fs.storage_options == {"use_listings_cache": False}
        assert fs.local_root is not None
    finally:
        fs.close()
