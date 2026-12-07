# Store files in IndexedDB

To build from source, install Rust, Node.js, pnpm and the wasm-bindgen CLI
version specified in `js/package.json`. In the checkout run:

```sh
rustup target add wasm32-unknown-unknown
pnpm --dir js install
pnpm --dir js build
```

Serve `js/dist` over HTTPS or localhost. Import `cdn/index.js` as an ES module,
with its sibling `pkg` directory available. Use one database name per collection
of files. A write to a new database creates it. For deeper paths, call
`fs.mkdir("orders/2026/12", true)` first.

```javascript
const { FileSystem } = await import("./cdn/index.js");
const fs = await FileSystem.connect();
const writer = await fs.writer("indexeddb://orders/latest", true);
try {
  await writer.write(new TextEncoder().encode("hello"));
  await writer.commit();
} finally {
  writer.free();
  fs.free();
}
```

The second argument to `writer` requests exclusive creation. If two callers
try to create the same file, one commit succeeds and the other reports
`already_exists`. Writers buffer the file in memory until commit. Calling
`abort()` or freeing a writer before commit releases its data.

## Use Python in the browser

Run `make dist-py-browser` in a development environment to build the pure
Python wheel. Install it and `fsspec` in Pyodide. Register the JavaScript module
before creating the filesystem. Use a JSPI-enabled browser and a promising
Python entry point.

```javascript
pyodide.registerJsModule("fsspec_indexeddb_js", await import("./cdn/index.js"));
await pyodide.runPythonAsync(`
import fsspec

fs = fsspec.filesystem("indexeddb")
with fs.open("indexeddb://orders/receipt", "xb") as output:
    output.write(b"order received")
assert fs.cat_file("orders/receipt") == b"order received"
fs.close()
`);
```

Files persist across page reloads on the same origin. The physical database for
`indexeddb://orders` is `fsspec-indexeddb:orders`. Its `entries` object store
uses relative path strings as keys and stores file contents as ArrayBuffers. Empty
directories use null values. Removing an empty database root removes its
directory entry. The browser retains the underlying schema.

In native Python each filesystem instance warns and creates its own temporary
directory. Closing that instance removes its data.
