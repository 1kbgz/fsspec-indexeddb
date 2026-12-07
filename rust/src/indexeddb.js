const prefix = "fsspec-indexeddb:";
const entries = "entries";

function fail(name, path) {
  throw new DOMException(path, name);
}

function result(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function root() {
  const factory = globalThis.indexedDB;
  if (!factory) fail("NotSupportedError", "IndexedDB is unavailable in this context");
  return factory;
}

async function openDatabase(factory, name, create) {
  const opening = factory.open(prefix + name, 1);
  let missing = false;
  opening.onupgradeneeded = () => {
    if (create) opening.result.createObjectStore(entries);
    else {
      missing = true;
      opening.transaction.abort();
    }
  };
  try {
    return await result(opening);
  } catch (error) {
    if (missing) fail("NotFoundError", name);
    throw error;
  }
}

async function transact(factory, path, mode, create, action) {
  const [name, ...parts] = path.split("/");
  if (!name) fail("InvalidStateError", "A database name is required");
  const db = await openDatabase(factory, name, create);
  try {
    const tx = db.transaction(entries, mode);
    const completed = new Promise((resolve, reject) => {
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error ?? new DOMException("Transaction aborted", "AbortError"));
    });
    // Observe either failure immediately, including aborts during an outstanding request.
    const work = (async () => {
      const store = tx.objectStore(entries);
      if (!(await result(store.count("")))) {
        if (!create) fail("NotFoundError", name);
        await result(store.put(null, ""));
      }
      return action(store, parts.join("/"));
    })();
    try {
      return (await Promise.all([work, completed]))[0];
    } catch (error) {
      try { tx.abort(); } catch { /* The request may have already aborted the transaction. */ }
      throw error;
    }
  } finally {
    db.close();
  }
}

function directoryInfo(name) {
  return { name, directory: true, size: 0 };
}

async function get(store, key) {
  const value = await result(store.get(key));
  if (value === undefined) fail("NotFoundError", key);
  return value;
}

function describe(value, name) {
  return value === null ? directoryInfo(name) : { name, size: value.byteLength, directory: false };
}

export async function info(factory, path) {
  if (!path) return directoryInfo("");
  return transact(factory, path, "readonly", false, async (store, key) =>
    describe(await get(store, key), path));
}

function children(key) {
  const start = key ? key + "/" : "";
  // '/' is immediately followed by '0' in UTF-16 key ordering.
  return key ? IDBKeyRange.bound(start, key + "0", false, true) : IDBKeyRange.lowerBound("", true);
}

export async function list(factory, path) {
  if (!path) {
    if (!factory.databases) fail("NotSupportedError", "This browser cannot enumerate databases");
    const names = (await factory.databases()).map(db => db.name).filter(n => n?.startsWith(prefix));
    const files = await Promise.all(names.map(async n => {
      try { return await info(factory, n.slice(prefix.length)); }
      catch (error) { if (error.name !== "NotFoundError") throw error; }
    }));
    return files.filter(Boolean).sort((a, b) => a.name.localeCompare(b.name));
  }
  return transact(factory, path, "readonly", false, async (store, key) => {
    const value = await get(store, key);
    if (value !== null) return [describe(value, path)];
    const found = [];
    const start = key ? key.length + 1 : 0;
    const cursor = store.openCursor(children(key));
    await new Promise((resolve, reject) => {
      cursor.onerror = () => reject(cursor.error);
      cursor.onsuccess = () => {
        const current = cursor.result;
        if (!current) return resolve();
        const suffix = current.key.slice(start);
        if (!suffix.includes("/")) found.push(describe(current.value, path + "/" + suffix));
        current.continue();
      };
    });
    return found;
  });
}

function parent(key) {
  const i = key.lastIndexOf("/");
  return i < 0 ? "" : key.slice(0, i);
}

async function checkParent(store, key) {
  const p = parent(key);
  if (await get(store, p) !== null) fail("NotADirectoryError", p);
}

export async function mkdir(factory, path, parents) {
  if (!path) return;
  const createDb = parents || !path.includes("/");
  return transact(factory, path, "readwrite", createDb, async (store, key) => {
    if (!key) return;
    if (!parents) await checkParent(store, key);
    const keys = parents ? key.split("/").map((_, i, parts) => parts.slice(0, i + 1).join("/")) : [key];
    for (const k of keys) {
      const value = await result(store.get(k));
      if (value === undefined) await result(store.add(null, k));
      else if (value !== null) fail("NotADirectoryError", k);
    }
  });
}

export async function remove(factory, path, directory) {
  if (!path) fail("InvalidStateError", "Cannot remove the filesystem root");
  return transact(factory, path, "readwrite", false, async (store, key) => {
    const value = await get(store, key);
    if ((value === null) !== directory) fail(directory ? "NotADirectoryError" : "IsADirectoryError", path);
    if (directory && await result(store.count(children(key)))) fail("InvalidModificationError", "Directory is not empty");
    await result(store.delete(key));
  });
}

export async function file(factory, path) {
  if (!path) fail("IsADirectoryError", path);
  return transact(factory, path, "readonly", false, async (store, key) => {
    const value = await get(store, key);
    if (value === null) fail("IsADirectoryError", path);
    return { size: value.byteLength, bytes: new Uint8Array(value) };
  });
}

export async function read(file, start, end) {
  return file.bytes.subarray(start, end);
}

export function begin(factory, path, exclusive) {
  if (!path.includes("/")) fail("IsADirectoryError", "A file path after the database name is required");
  return { factory, path, exclusive, parts: [] };
}

export async function write(state, data) {
  if (!state.parts) fail("InvalidStateError", "Writer is closed");
  // Copy the borrowed WASM view before control returns to Rust.
  state.parts.push(data.slice());
}

export async function commit(state) {
  if (!state.parts) fail("InvalidStateError", "Writer is closed");
  const chunks = state.parts;
  state.parts = null;
  const bytes = await new Blob(chunks).arrayBuffer();
  return transact(state.factory, state.path, "readwrite", true, async (store, key) => {
    await checkParent(store, key);
    if (state.exclusive) await result(store.add(bytes, key));
    else {
      if (await result(store.get(key)) === null) fail("IsADirectoryError", key);
      await result(store.put(bytes, key));
    }
  });
}

export async function abort(state) {
  state.parts = null;
}
