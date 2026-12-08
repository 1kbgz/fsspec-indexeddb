use pyo3::prelude::*;

/// Python distributions contain browser assets; IndexedDB executes in the browser.
#[pymodule]
fn fsspec_indexeddb(m: &Bound<PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}
