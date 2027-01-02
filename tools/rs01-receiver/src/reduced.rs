//! Local diagnostic GPU lease metadata and immutable reduced input. No GPU
//! handles, native BGRA bytes, presentation PTS or source hashes/authority.
use super::{monotonic_ns, Error, Hash, PairKey, Result};
use sha2::{Digest, Sha256};

pub const REDUCED_FRAME_BYTES: usize = 3 * 256 * 384 * 4;
pub const LEASE_FRESHNESS_NS: u64 = 250_000_000;

// Exact value-only mirror of CompositeGpuCopyStamp/CompositeLeaseToken.
// This is not a binary C ABI or an assertion of physical texture ownership.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CompositeStamp {
    pub app: u32,
    pub width: u32,
    pub height: u32,
    pub refresh: u32,
    pub window: u64,
    pub commit: u64,
    pub ready_ns: u64,
    pub focus: u64,
    pub connector_id: u64,
}
impl CompositeStamp {
    fn valid(self) -> bool {
        self.app != 0
            && self.window != 0
            && self.commit != 0
            && self.ready_ns != 0
            && self.focus != 0
            && self.connector_id != 0
            && self.refresh != 0
            && (2..=1920).contains(&self.width)
            && (2..=1080).contains(&self.height)
    }
    fn domain(self, b: Self) -> bool {
        self.valid()
            && b.valid()
            && self.app == b.app
            && self.window == b.window
            && self.focus == b.focus
            && self.connector_id == b.connector_id
            && self.width == b.width
            && self.height == b.height
            && self.refresh == b.refresh
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CompositeSlot {
    pub index: usize,
    pub ticket: u64,
    pub sequence: u64,
    pub stamp: CompositeStamp,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CompositeLeaseToken {
    pub generation: u64,
    pub serial: u64,
    pub deadline: u64,
    pub a: CompositeSlot,
    pub b: CompositeSlot,
}
impl CompositeLeaseToken {
    fn key(self, session_generation: u64, now: u64) -> Result<PairKey> {
        let a = self.a;
        let b = self.b;
        if self.generation != self.serial
            || self.serial == 0
            || self.serial > (u64::MAX >> 4)
            || a.index >= 2
            || b.index >= 2
            || a.index == b.index
            || a.ticket == 0
            || b.ticket <= a.ticket
            || a.sequence == 0
            || b.sequence <= a.sequence
            || !a.stamp.domain(b.stamp)
            || b.stamp.commit <= a.stamp.commit
            || !b
                .stamp
                .ready_ns
                .checked_sub(a.stamp.ready_ns)
                .is_some_and(|gap| (2..=100_000_000).contains(&gap))
            || now < b.stamp.ready_ns
            || a.stamp.ready_ns.checked_add(LEASE_FRESHNESS_NS) != Some(self.deadline)
            || now >= self.deadline
        {
            return Err(Error::InvalidPair);
        }
        // These are diagnostic acquired-ready times, never display PTS.
        let key = PairKey {
            generation: session_generation,
            pair: self.serial,
            first: a.stamp.commit,
            second: b.stamp.commit,
            width: b.stamp.width,
            height: b.stamp.height,
            a_pts: a.stamp.ready_ns,
            b_pts: b.stamp.ready_ns,
            deadline: self.deadline,
        };
        key.validate(now)?;
        Ok(key)
    }
}
/// One trusted independently supplied lease token and SHA256 pair. The native
/// textures remain with the external GPU owner through the whole diagnostic.
/// The exact Arc identity is retained across the same RS01/RA01/SA01 exchange.
pub struct ReducedLease {
    token: CompositeLeaseToken,
    key: PairKey,
    a: Box<[u8]>,
    b: Box<[u8]>,
    digests: [Hash; 2],
}
impl ReducedLease {
    pub fn new(
        session_generation: u64,
        token: CompositeLeaseToken,
        a: Box<[u8]>,
        b: Box<[u8]>,
        expected: [Hash; 2],
    ) -> Result<Self> {
        let key = token.key(session_generation, monotonic_ns()?)?;
        for (frame, hash) in [(&a, expected[0]), (&b, expected[1])] {
            if frame.len() != REDUCED_FRAME_BYTES
                || hash == [0; 32]
                || Hash::from(Sha256::digest(frame)) != hash
                || frame.chunks_exact(4).any(|x| {
                    let f = f32::from_le_bytes(x.try_into().unwrap());
                    !f.is_finite() || !(0.0..=1.0).contains(&f)
                })
            {
                return Err(Error::InvalidPair);
            }
        }
        if token.key(session_generation, monotonic_ns()?)? != key {
            return Err(Error::InvalidPair);
        }
        Ok(Self {
            token,
            key,
            a,
            b,
            digests: expected,
        })
    }
    pub fn token(&self) -> CompositeLeaseToken {
        self.token
    }
    pub fn key(&self) -> PairKey {
        self.key
    }
    pub fn reduced(&self) -> [&[u8]; 2] {
        [&self.a, &self.b]
    }
    pub fn reduced_digests(&self) -> [Hash; 2] {
        self.digests
    }
}

/// Fixed per-session selected domain and exact last accepted B anchor. Only
/// value metadata and reduced digest survive consumption, never frame bytes.
pub(super) struct ReducedAnchor {
    b: CompositeSlot,
    digest: Hash,
}
impl ReducedAnchor {
    pub(super) fn from_lease(lease: &ReducedLease) -> Self {
        Self {
            b: lease.token.b,
            digest: lease.digests[1],
        }
    }
    pub(super) fn accepts(&self, next: &ReducedLease) -> bool {
        self.accepts_identity(next.token.a, next.digests[0])
    }
    fn accepts_identity(&self, a: CompositeSlot, digest: Hash) -> bool {
        self.b.stamp.domain(a.stamp)
            && if a.stamp.commit == self.b.stamp.commit {
                // Same commit means same entire prior B ownership stamp, not
                // merely equal geometry/time or a newly copied apparent anchor.
                a == self.b && digest == self.digest
            } else {
                // No overlap: both ticket/stock sequence and real commit/ready
                // order must progress in the exact same selected domain.
                a.stamp.commit > self.b.stamp.commit
                    && a.stamp.ready_ns > self.b.stamp.ready_ns
                    && a.ticket > self.b.ticket
                    && a.sequence > self.b.sequence
            }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn stamp() -> CompositeStamp {
        CompositeStamp {
            app: 42,
            width: 640,
            height: 360,
            refresh: 60000,
            window: 1,
            commit: 3,
            ready_ns: 100,
            focus: 2,
            connector_id: 7,
        }
    }
    #[test]
    fn anchor_exact_overlap_digest_and_all_domain_members() {
        let old = CompositeSlot {
            index: 1,
            ticket: 2,
            sequence: 3,
            stamp: stamp(),
        };
        let anchor = ReducedAnchor {
            b: old,
            digest: [1; 32],
        };
        let b = CompositeSlot {
            index: 0,
            ticket: 3,
            sequence: 4,
            stamp: CompositeStamp {
                commit: 4,
                ready_ns: 105,
                ..old.stamp
            },
        };
        assert!(anchor.accepts_identity(old, [1; 32]));
        assert!(!anchor.accepts_identity(old, [9; 32]));
        for mutate in [0, 1, 2, 3, 4, 5, 6] {
            let mut a = old;
            match mutate {
                0 => a.stamp.app += 1,
                1 => a.stamp.window += 1,
                2 => a.stamp.focus += 1,
                3 => a.stamp.connector_id += 1,
                4 => a.stamp.refresh += 1,
                5 => a.stamp.width += 1,
                _ => a.stamp.height += 1,
            }
            assert!(!anchor.accepts_identity(a, [1; 32]));
        }
        assert!(anchor.accepts_identity(b, [2; 32]));
        let mut a = b;
        a.sequence = old.sequence;
        assert!(!anchor.accepts_identity(a, [2; 32]));
    }
}
