"""IndexedDB through Pyodide, with isolated temporary storage on native Python."""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import warnings
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, Self

from fsspec.implementations.local import LocalFileSystem
from fsspec.spec import AbstractBufferedFile, AbstractFileSystem


@dataclass(frozen=True, kw_only=True)
class IndexedDBFileSystemOptions:
    """IndexedDB uses browser-provided settings and has no backend-specific options."""


class IndexedDBFileSystem(AbstractFileSystem):
    """Browser IndexedDB or a warned, per-instance temporary local filesystem.

    Browser calls require Pyodide JSPI and a promising Python entry point, such
    as ``runPythonAsync``. Register the JavaScript package as ``fsspec_indexeddb_js``
    with ``pyodide.registerJsModule`` before constructing this filesystem.
    """

    protocol = "indexeddb"
    storage_options_type = IndexedDBFileSystemOptions
    root_marker = ""
    cachable = False

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._closed = False
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        self._browser: Any = None
        self._ffi: Any = None
        self._local: LocalFileSystem | None = None
        if sys.platform == "emscripten":
            self._ffi = import_module("pyodide.ffi")
            self._check_sync()
            try:
                module = import_module("fsspec_indexeddb_js")
            except ImportError as error:
                raise RuntimeError(
                    "Register the fsspec-indexeddb JavaScript module with pyodide.registerJsModule('fsspec_indexeddb_js', module)"
                ) from error
            self._browser = self._ffi.run_sync(module.FileSystem.connect())
        else:
            warnings.warn(
                "IndexedDB requires browser Pyodide; using an isolated temporary local directory. Data is removed when this filesystem closes.",
                RuntimeWarning,
                stacklevel=2,
            )
            self._temporary = tempfile.TemporaryDirectory(prefix="fsspec-indexeddb-")
            Path(self._temporary.name, "data").mkdir()
            self._local = LocalFileSystem(auto_mkdir=False)

    @classmethod
    def _strip_protocol(cls, path: Any) -> str:
        path = os.fspath(path)
        path = path.removeprefix("indexeddb://").removeprefix("indexeddb::").strip("/")
        if "\\" in path or "\0" in path or any(part in {".", ".."} for part in path.split("/")):
            raise ValueError("IndexedDB paths cannot contain dot components, backslashes, or NUL")
        return "/".join(part for part in path.split("/") if part)

    @property
    def local_root(self) -> str | None:
        """Temporary directory in native Python; None for browser IndexedDB."""
        return str(Path(self._temporary.name, "data")) if self._temporary is not None else None

    def _check_open(self) -> None:
        if self._closed:
            raise ValueError("IndexedDB filesystem is closed")

    def _check_sync(self) -> None:
        if not self._ffi.can_run_sync():
            raise RuntimeError("IndexedDB requires Pyodide JSPI; call Python through runPythonAsync or callPromising in a supporting browser")

    def _path(self, path: Any) -> str:
        self._check_open()
        path = self._strip_protocol(path)
        if self._temporary is None:
            return path
        root = Path(self._temporary.name, "data").resolve()
        result = root.joinpath(path).resolve()
        if not result.is_relative_to(root):
            raise ValueError("IndexedDB path escapes its temporary directory")
        return str(result)

    def _call(self, target: Any, method: str, *args: Any) -> Any:
        self._check_open()
        self._check_sync()
        try:
            return self._ffi.run_sync(getattr(target, method)(*args))
        except self._ffi.JsException as error:
            code = getattr(error.js_error, "code", None)
            kind = {
                "not_found": FileNotFoundError,
                "already_exists": FileExistsError,
                "permission_denied": PermissionError,
                "is_a_directory": IsADirectoryError,
                "not_a_directory": NotADirectoryError,
                "not_supported": NotImplementedError,
                "invalid": ValueError,
            }.get(code, OSError)
            raise kind(str(error)) from error

    def info(self, path: Any, **kwargs: Any) -> dict[str, Any]:
        name = self._strip_protocol(path)
        path = self._path(name)
        if self._local is not None:
            info = self._local.info(path, **kwargs)
        else:
            info = self._call(self._browser, "info", path).to_py()
        return {**info, "name": name}

    def ls(self, path: Any, detail: bool = True, **kwargs: Any) -> list[Any]:
        path = self._path(path)
        if self._local is not None:
            assert self.local_root is not None
            root = Path(self.local_root).resolve()
            entries = []
            for info in self._local.ls(path, detail=True, **kwargs):
                name = Path(info["name"]).relative_to(root).as_posix()
                self._path(name)
                entries.append({**info, "name": name})
        else:
            entries = self._call(self._browser, "ls", path).to_py()
        entries.sort(key=lambda info: info["name"])
        return entries if detail else [info["name"] for info in entries]

    def mkdir(self, path: Any, create_parents: bool = True, **kwargs: Any) -> None:
        path = self._path(path)
        if self._local is not None:
            self._local.mkdir(path, create_parents=create_parents, **kwargs)
        else:
            self._call(self._browser, "mkdir", path, create_parents)

    def makedirs(self, path: Any, exist_ok: bool = False) -> None:
        self._path(path)
        if self.exists(path):
            if not exist_ok or not self.isdir(path):
                raise FileExistsError(path)
            return
        self.mkdir(path, create_parents=True)

    def rmdir(self, path: Any) -> None:
        if not self._strip_protocol(path):
            raise ValueError("Cannot remove the IndexedDB root")
        path = self._path(path)
        if self._local is not None:
            self._local.rmdir(path)
        else:
            self._call(self._browser, "rmdir", path)

    def rm_file(self, path: Any) -> None:
        path = self._path(path)
        if self._local is not None:
            self._local.rm_file(path)
        else:
            self._call(self._browser, "rmFile", path)

    def rm(self, path: Any, recursive: bool = False, maxdepth: int | None = None) -> None:
        for name in reversed(self.expand_path(path, recursive=recursive, maxdepth=maxdepth)):
            if self.isdir(name):
                self.rmdir(name)
            else:
                self.rm_file(name)

    def cp_file(self, path1: Any, path2: Any, **kwargs: Any) -> None:
        if self._local is not None:
            with self.open(path1, "rb") as source, self.open(path2, "wb") as target:
                shutil.copyfileobj(source, target)
        else:
            self._call(self._browser, "cpFile", self._path(path1), self._path(path2))

    def cat_file(self, path: Any, start: int | None = None, end: int | None = None, **kwargs: Any) -> bytes:
        path = self._path(path)
        if self._local is not None:
            return self._local.cat_file(path, start=start, end=end, **kwargs)
        return bytes(self._call(self._browser, "catFile", path, start, end).to_py())

    def pipe_file(self, path: Any, value: bytes, mode: str = "overwrite", **kwargs: Any) -> None:
        if mode not in {"overwrite", "create"}:
            raise ValueError("Expected overwrite or create")
        with self.open(path, "xb" if mode == "create" else "wb", **kwargs) as handle:
            handle.write(value)

    def _open(
        self,
        path: Any,
        mode: str = "rb",
        block_size: int | None = None,
        autocommit: bool = True,
        cache_options: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        name = self._strip_protocol(path)
        path = self._path(name)
        if mode not in {"rb", "wb", "xb"}:
            raise NotImplementedError("IndexedDB supports rb, wb and xb modes")
        if "/" not in name:
            raise IsADirectoryError(name)
        if self._local is not None:
            if mode != "rb":
                database = self._path(name.split("/", 1)[0])
                Path(database).mkdir(exist_ok=True)
                if os.path.isdir(path):
                    raise IsADirectoryError(name)
                return _TemporaryWriter(self, name, exclusive=mode == "xb", autocommit=autocommit)
            file = self._local._open(path, mode=mode, block_size=block_size, cache_options=cache_options, **kwargs)
            file._indexeddb_owner = self
            return file
        return IndexedDBFile(self, path, mode=mode, block_size=block_size, autocommit=autocommit, cache_options=cache_options, **kwargs)

    def close(self) -> None:
        """Release browser state or delete the native temporary directory."""
        if self._closed:
            return
        if self._browser is not None:
            self._browser.free()
        if self._temporary is not None:
            self._temporary.cleanup()
        self._closed = True

    def __enter__(self) -> Self:
        self._check_open()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class _TemporaryWriter(io.BufferedWriter):
    """Stage native writes beside the destination until close or transaction commit."""

    def __init__(self, fs: IndexedDBFileSystem, name: str, *, exclusive: bool, autocommit: bool) -> None:
        assert fs.local_root is not None
        fd, stage = tempfile.mkstemp(dir=Path(fs.local_root).parent)
        super().__init__(io.FileIO(fd, mode="wb"))
        self._stage: str | None = stage
        self._fs = fs
        self._name = name
        self._exclusive = exclusive
        self._autocommit = autocommit

    def close(self) -> None:
        if not self.closed:
            super().close()
            if self._autocommit:
                self.commit()

    def commit(self) -> None:
        super().close()
        if self._stage is not None:
            try:
                target = self._fs._path(self._name)
                if self._exclusive:
                    os.link(self._stage, target)
                else:
                    os.replace(self._stage, target)
            finally:
                self.discard()

    def discard(self) -> None:
        try:
            super().close()
        finally:
            if self._stage is not None:
                Path(self._stage).unlink(missing_ok=True)
                self._stage = None

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        if exc_type is None:
            self.close()
        else:
            self.discard()

    def __del__(self) -> None:
        if getattr(self, "_stage", None) is not None:
            self.discard()


class IndexedDBFile(AbstractBufferedFile):
    """Buffered fsspec file over the browser's reader or replacement writer."""

    def __init__(self, fs: IndexedDBFileSystem, path: str, **kwargs: Any) -> None:
        self._handle: Any = None
        super().__init__(fs, path, **kwargs)
        self._handle = fs._call(fs._browser, "open", path) if self.mode == "rb" else fs._call(fs._browser, "writer", path, self.mode == "xb")

    def _fetch_range(self, start: int, end: int) -> bytes:
        self.fs._call(self._handle, "seek", start)
        return bytes(self.fs._call(self._handle, "read", end - start).to_py())

    def _upload_chunk(self, final: bool = False) -> None:
        data = self.buffer.getvalue()
        if data:
            self.fs._call(self._handle, "write", self.fs._ffi.to_js(memoryview(data)))
        if final and self.autocommit:
            self.commit()

    def commit(self) -> None:
        if self.mode in {"wb", "xb"} and not self.closed and not self.forced:
            self.flush(force=True)
        if self._handle is not None and self.mode in {"wb", "xb"}:
            self.fs._call(self._handle, "commit")
            self._handle.free()
            self._handle = None

    def __exit__(self, *args: object) -> None:
        if args and args[0] is not None:
            self.discard()
        else:
            self.close()

    def discard(self) -> None:
        self.closed = True
        if self._handle is not None:
            try:
                self.fs._call(self._handle, "close" if self.mode == "rb" else "abort")
            finally:
                self._handle.free()
                self._handle = None

    def close(self) -> None:
        if self.closed:
            return
        try:
            super().close()
        except BaseException:
            self.discard()
            raise
        if self.mode == "rb":
            self.discard()

    def __del__(self) -> None:
        # Finalizers can release buffered chunks without entering JSPI.
        if getattr(self, "_handle", None) is not None:
            self._handle.free()
            self._handle = None
