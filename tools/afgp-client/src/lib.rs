//! Strict local AFGP v1 client for a caller-selected trusted NPU worker.
//! The client is only a transport and history validator: a protocol success
//! does not prove execution on hardware. No capture, model selection, remote
//! connection, CPU/GPU model fallback or pixel/texture logging is performed.
//! The caller owns the actual trusted command and retains the original frames
//! identified by the returned IDs. Use one client per serial worker stream.

#![cfg(target_os = "linux")]

mod transport;
mod wire;

use std::fmt;
use std::io;
use std::process::ExitStatus;

pub use transport::WorkerClient;
pub use wire::{Reply, TexturePack, FRAME_BYTES, MAX_REQUESTS, TEXTURE_BYTES, TEXTURE_PLANE_BYTES};

#[derive(Debug)]
pub enum ClientError {
    Protocol(&'static str),
    InvalidInput(&'static str),
    Io(&'static str, io::Error),
    Exit(ExitStatus),
    WorkerAllocation,
    Fatal,
    Timeout,
    Closed,
}

impl fmt::Display for ClientError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Protocol(message) => write!(f, "AFGP protocol error: {message}"),
            Self::InvalidInput(message) => write!(f, "AFGP request rejected: {message}"),
            Self::Io(operation, error) => write!(f, "AFGP {operation}: {error}"),
            Self::Exit(status) => write!(f, "AFGP worker failed: {status}"),
            Self::WorkerAllocation => f.write_str("cannot allocate bounded AFGP textures"),
            Self::Fatal => f.write_str("AFGP worker reported fatal failure"),
            Self::Timeout => f.write_str("AFGP worker deadline expired"),
            Self::Closed => f.write_str("AFGP worker is closed"),
        }
    }
}

impl std::error::Error for ClientError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(_, error) => Some(error),
            _ => None,
        }
    }
}
