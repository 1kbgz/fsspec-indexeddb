# fsspec-indexeddb

IndexedDB filesystem backend for fsspec-rs

[![Build Status](https://github.com/1kbgz/fsspec-indexeddb/actions/workflows/build.yaml/badge.svg?branch=main&event=push)](https://github.com/1kbgz/fsspec-indexeddb/actions/workflows/build.yaml)
[![codecov](https://codecov.io/gh/1kbgz/fsspec-indexeddb/branch/main/graph/badge.svg)](https://codecov.io/gh/1kbgz/fsspec-indexeddb)
[![License](https://img.shields.io/github/license/1kbgz/fsspec-indexeddb)](https://github.com/1kbgz/fsspec-indexeddb)
[![PyPI](https://img.shields.io/pypi/v/fsspec-indexeddb.svg)](https://pypi.python.org/pypi/fsspec-indexeddb)

Use `indexeddb://<database>/<path>` to store files in a browser's IndexedDB.
Rust implements the `fsspec_rs::AsyncFileSystem` trait. JavaScript and Pyodide
use the same WebAssembly backend.

```javascript
import { FileSystem } from "fsspec-indexeddb";

const fs = await FileSystem.connect();
await fs.pipeFile("indexeddb://orders/today", Uint8Array.of(10, 20));
const bytes = await fs.catFile("orders/today"); // Uint8Array [10, 20]
fs.free();
```

In Pyodide, register the JavaScript module and use Python fsspec to open the
same path. Native Python uses an isolated temporary directory and emits a
warning. See [browser usage](docs/src/browser.md) for setup and write semantics.

> [!NOTE]
> This library was generated using [copier](https://copier.readthedocs.io/en/stable/) from the [Base Python Project Template repository](https://github.com/python-project-templates/base).
