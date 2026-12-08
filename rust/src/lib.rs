//! Async browser IndexedDB backend for fsspec-rs.
//!
//! Build for wasm32-unknown-unknown to use the browser backend.

#[cfg(any(test, all(target_arch = "wasm32", target_os = "unknown")))]
mod path;

#[cfg(all(target_arch = "wasm32", target_os = "unknown"))]
mod browser;
#[cfg(all(target_arch = "wasm32", target_os = "unknown"))]
pub use browser::{IndexedDb, IndexedDbWriter};
