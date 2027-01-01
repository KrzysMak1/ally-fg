use crate::ClientError;
use std::fmt;

pub const FRAME_BYTES: usize = 384 * 256 * 4;
pub const TEXTURE_PLANE_BYTES: usize = 192 * 128 * 4 * 2;
pub const TEXTURE_BYTES: usize = 3 * TEXTURE_PLANE_BYTES;
pub const MAX_REQUESTS: usize = 65_536;
pub(crate) const HEADER_BYTES: usize = 36;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Kind {
    Primed,
    Static,
    Cut,
    Stale,
    Ready,
}

#[derive(Clone, Copy)]
pub(crate) struct Header {
    pub(crate) kind: Kind,
    generation: u64,
    first: u64,
    second: u64,
}

pub(crate) fn request_header(generation: u64, current: u64) -> [u8; HEADER_BYTES] {
    let mut bytes = [0; HEADER_BYTES];
    bytes[..4].copy_from_slice(b"AFGP");
    bytes[4..6].copy_from_slice(&1u16.to_le_bytes());
    bytes[6..8].copy_from_slice(&1u16.to_le_bytes());
    bytes[8..12].copy_from_slice(&(FRAME_BYTES as u32).to_le_bytes());
    bytes[12..20].copy_from_slice(&generation.to_le_bytes());
    bytes[20..28].copy_from_slice(&current.to_le_bytes());
    // second ID reserved zero
    bytes
}

/// Decode only a complete fixed-size header. No payload allocation is based
/// on worker-provided lengths.
pub(crate) fn decode_reply(bytes: &[u8; HEADER_BYTES]) -> Result<Header, ClientError> {
    if &bytes[..4] != b"AFGP" || u16::from_le_bytes(bytes[4..6].try_into().unwrap()) != 1 {
        return Err(ClientError::Protocol("wrong magic or version"));
    }
    let kind = u16::from_le_bytes(bytes[6..8].try_into().unwrap());
    let length = u32::from_le_bytes(bytes[8..12].try_into().unwrap());
    let generation = u64::from_le_bytes(bytes[12..20].try_into().unwrap());
    let first = u64::from_le_bytes(bytes[20..28].try_into().unwrap());
    let second = u64::from_le_bytes(bytes[28..36].try_into().unwrap());
    if kind == 7 {
        if (length, generation, first, second) != (0, 0, 0, 0) {
            return Err(ClientError::Protocol("malformed fatal response"));
        }
        return Err(ClientError::Fatal);
    }
    let kind = match kind {
        2 => Kind::Primed,
        3 => Kind::Static,
        4 => Kind::Cut,
        5 => Kind::Stale,
        6 => Kind::Ready,
        _ => return Err(ClientError::Protocol("unknown response kind")),
    };
    let expected = if kind == Kind::Ready {
        TEXTURE_BYTES
    } else {
        0
    };
    if length as usize != expected {
        return Err(ClientError::Protocol("incorrect response payload length"));
    }
    Ok(Header {
        kind,
        generation,
        first,
        second,
    })
}

/// Three contiguous little-endian RGBA16F planes, 192x128 each, t2/t3/t4
/// order (flow A, flow B, logits). No decoding or native-endian conversion.
pub struct TexturePack(Vec<u8>);

impl TexturePack {
    pub(crate) fn validate(bytes: Vec<u8>) -> Result<Self, ClientError> {
        if bytes.len() != TEXTURE_BYTES {
            return Err(ClientError::Protocol("incorrect texture size"));
        }
        if bytes
            .chunks_exact(2)
            .any(|pair| u16::from_le_bytes([pair[0], pair[1]]) & 0x7c00 == 0x7c00)
        {
            return Err(ClientError::Protocol("nonfinite binary16 texture element"));
        }
        Ok(Self(bytes))
    }

    pub fn as_bytes(&self) -> &[u8] {
        &self.0
    }

    pub fn plane(&self, index: usize) -> Option<&[u8]> {
        if index < 3 {
            let start = index * TEXTURE_PLANE_BYTES;
            Some(&self.0[start..start + TEXTURE_PLANE_BYTES])
        } else {
            None
        }
    }
}

impl fmt::Debug for TexturePack {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("TexturePack")
            .field("bytes", &self.0.len())
            .finish_non_exhaustive()
    }
}

#[derive(Debug)]
pub enum Reply {
    Primed {
        generation: u64,
        current: u64,
    },
    Static {
        generation: u64,
        previous: u64,
        current: u64,
    },
    Cut {
        generation: u64,
        previous: u64,
        current: u64,
    },
    Stale {
        generation: u64,
        current: u64,
    },
    Ready {
        generation: u64,
        previous: u64,
        current: u64,
        textures: TexturePack,
    },
}

#[derive(Default)]
pub(crate) struct History {
    anchor: Option<(u64, u64)>,
    count: usize,
}

impl History {
    pub(crate) fn check_count(&self) -> Result<(), ClientError> {
        if self.count >= MAX_REQUESTS {
            Err(ClientError::InvalidInput("request batch limit exceeded"))
        } else {
            Ok(())
        }
    }

    pub(crate) fn validate(
        &self,
        header: &Header,
        generation: u64,
        current: u64,
    ) -> Result<(), ClientError> {
        if header.generation != generation || header.second != current {
            return Err(ClientError::Protocol("response IDs do not match request"));
        }
        match self.anchor.filter(|(gen, _)| *gen == generation) {
            None if header.kind == Kind::Primed && header.first == current => Ok(()),
            None => Err(ClientError::Protocol("new generation must prime")),
            Some((_, anchor)) if current <= anchor => {
                if header.kind == Kind::Stale && header.first == current {
                    Ok(())
                } else {
                    Err(ClientError::Protocol(
                        "stale request requires stale response",
                    ))
                }
            }
            Some((_, anchor)) => {
                if matches!(header.kind, Kind::Static | Kind::Cut | Kind::Ready)
                    && header.first == anchor
                {
                    Ok(())
                } else {
                    Err(ClientError::Protocol(
                        "response does not match cached anchor",
                    ))
                }
            }
        }
    }

    /// Commit only after the complete texture payload has been validated.
    pub(crate) fn commit(
        &mut self,
        header: Header,
        textures: Option<TexturePack>,
    ) -> Result<Reply, ClientError> {
        let Header {
            kind,
            generation,
            first: previous,
            second: current,
        } = header;
        let reply = match kind {
            Kind::Primed => Reply::Primed {
                generation,
                current,
            },
            Kind::Static => Reply::Static {
                generation,
                previous,
                current,
            },
            Kind::Cut => Reply::Cut {
                generation,
                previous,
                current,
            },
            Kind::Stale => Reply::Stale {
                generation,
                current,
            },
            Kind::Ready => Reply::Ready {
                generation,
                previous,
                current,
                textures: textures.ok_or(ClientError::Protocol("missing textures"))?,
            },
        };
        if matches!(kind, Kind::Primed | Kind::Ready | Kind::Cut) {
            self.anchor = Some((generation, current));
        }
        self.count += 1;
        Ok(reply)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_request_header_supports_full_uint64_id_range() {
        let header = request_header(u64::MAX, 0);
        assert_eq!(&header[..4], b"AFGP");
        assert_eq!(&header[4..8], &[1, 0, 1, 0]);
        assert_eq!(
            u32::from_le_bytes(header[8..12].try_into().unwrap()),
            FRAME_BYTES as u32
        );
        assert_eq!(
            u64::from_le_bytes(header[12..20].try_into().unwrap()),
            u64::MAX
        );
        assert_eq!(&header[20..36], &[0; 16]);
    }

    #[test]
    fn batch_capacity_reached_exactly_at_65536_completed_requests() {
        let mut history = History {
            anchor: Some((0, 5)),
            count: MAX_REQUESTS - 1,
        };
        assert!(history.check_count().is_ok());
        let reply = Header {
            kind: Kind::Static,
            generation: 0,
            first: 5,
            second: 7,
        };
        history.validate(&reply, 0, 7).unwrap();
        history.commit(reply, None).unwrap();
        assert_eq!(history.anchor, Some((0, 5)));
        assert_eq!(history.count, MAX_REQUESTS);
        assert!(matches!(
            history.check_count(),
            Err(ClientError::InvalidInput(_))
        ));
    }

    #[test]
    fn binary16_nonfinite_sign_and_nan_payloads_are_all_rejected() {
        for bits in [0x7c00u16, 0xfc00, 0x7c01, 0x7e00, 0xfc01, 0xfe00] {
            let mut data = vec![0; TEXTURE_BYTES];
            data[TEXTURE_BYTES - 2..].copy_from_slice(&bits.to_le_bytes());
            assert!(matches!(
                TexturePack::validate(data),
                Err(ClientError::Protocol(_))
            ));
        }
    }
}
