//! Private neutral RIFE C ABI candidate. Default release has no launch or
//! neutral inference exports. No production NPU/presentation authority.
#![cfg(target_os = "linux")]
#[cfg(any(test, feature = "neutral-test"))]
mod neutral;
#[cfg(any(test, feature = "neutral-test"))]
pub use neutral::*;
