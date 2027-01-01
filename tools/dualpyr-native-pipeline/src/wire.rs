#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn af01(w: u32, h: u32, stride: u32, size: u32, pts: u64) -> Vec<u8> {
        let mut bytes = b"AF01RGBA".to_vec();
        for n in [w, h, stride, size] {
            bytes.extend_from_slice(&n.to_le_bytes());
        }
        bytes.extend_from_slice(&pts.to_le_bytes());
        bytes
    }

    #[test]
    fn af01_channel_order_pts_and_geometry_are_exact() {
        let mut data = af01(1, 1, 4, 4, 0);
        data.extend_from_slice(&[11, 22, 33, 44]);
        let frame = read_frame(&mut Cursor::new(data), None).unwrap();
        assert_eq!(
            (frame.geometry.width, frame.geometry.height, frame.pts),
            (1, 1, 0)
        );
        assert_eq!(frame.bgra, [33, 22, 11, 44]);
    }

    #[test]
    fn af01_rejects_bad_headers_before_payload_read() {
        let mut wrong = af01(1, 1, 4, 4, 0);
        wrong[4] = b'X';
        for data in [
            wrong,
            af01(0, 1, 0, 0, 0),
            af01(1921, 1, 7684, 7684, 0),
            af01(1, 1081, 4, 4324, 0),
            af01(1, 1, 8, 8, 0),
            af01(1, 1, 4, 3, 0),
            af01(u32::MAX, u32::MAX, u32::MAX, u32::MAX, 0),
            af01(1, 1, 4, 4, u64::MAX),
        ] {
            let mut reader = Cursor::new(data);
            assert!(read_frame(&mut reader, None).is_err());
            assert_eq!(reader.position(), 32);
        }
    }

    #[test]
    fn strict_input_order_and_boundary() {
        for pts in [0, 5] {
            let mut data = af01(1, 1, 4, 4, pts);
            data.extend_from_slice(&[0; 4]);
            assert!(read_frame(&mut Cursor::new(data), Some(5)).is_err());
        }
        assert!(read_frame(&mut Cursor::new(vec![0; 31]), None).is_err());
        assert!(read_frame(&mut Cursor::new(af01(1, 1, 4, 4, 0)), None).is_err());
        assert!(require_eof(&mut Cursor::new(vec![0])).is_err());
        assert!(require_eof(&mut Cursor::new(Vec::<u8>::new())).is_ok());
    }

    #[test]
    fn af02_typed_header_and_real_pixels_are_exact_rgba() {
        let geometry = Geometry {
            width: 1,
            height: 1,
        };
        let packet = Packet {
            kind: Kind::Generated,
            geometry,
            pts: 12,
            generation: 3,
            first: 7,
            second: 9,
            bgra: &[33, 22, 11, 44],
        };
        let mut out = Vec::new();
        write_packet(&mut out, &packet).unwrap();
        assert_eq!(&out[..8], b"AF02RGBA");
        assert_eq!(u16::from_le_bytes(out[8..10].try_into().unwrap()), 2);
        assert_eq!(&out[10..12], &[0, 0]);
        assert_eq!(u32::from_le_bytes(out[12..16].try_into().unwrap()), 1);
        assert_eq!(u32::from_le_bytes(out[16..20].try_into().unwrap()), 1);
        assert_eq!(u32::from_le_bytes(out[20..24].try_into().unwrap()), 4);
        assert_eq!(u32::from_le_bytes(out[24..28].try_into().unwrap()), 4);
        assert_eq!(&out[28..32], &[0; 4]);
        for (i, n) in [12u64, 3, 7, 9].into_iter().enumerate() {
            assert_eq!(
                u64::from_le_bytes(out[32 + 8 * i..40 + 8 * i].try_into().unwrap()),
                n
            );
        }
        assert_eq!(&out[64..], &[11, 22, 33, 44]);
    }
}

use crate::Result;
use std::io::{Read, Write};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Geometry {
    pub width: u32,
    pub height: u32,
}
pub struct Frame {
    pub geometry: Geometry,
    pub pts: u64,
    pub bgra: Vec<u8>,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Kind {
    Real,
    Generated,
}
pub struct Packet<'a> {
    pub kind: Kind,
    pub geometry: Geometry,
    pub pts: u64,
    pub generation: u64,
    pub first: u64,
    pub second: u64,
    pub bgra: &'a [u8],
}
pub fn read_frame(reader: &mut impl Read, previous: Option<u64>) -> Result<Frame> {
    let mut h = [0; 32];
    reader.read_exact(&mut h)?;
    if &h[..8] != b"AF01RGBA" {
        return Err("unsupported AF01 version or format".into());
    }
    let width = u32::from_le_bytes(h[8..12].try_into().unwrap());
    let height = u32::from_le_bytes(h[12..16].try_into().unwrap());
    let stride = u32::from_le_bytes(h[16..20].try_into().unwrap());
    let payload = u32::from_le_bytes(h[20..24].try_into().unwrap());
    let pts = u64::from_le_bytes(h[24..32].try_into().unwrap());
    let geometry = Geometry { width, height };
    let extent = geometry.extent()?;
    if width.checked_mul(4) != Some(stride) || payload as usize != extent.bytes() {
        return Err("invalid AF01 packed RGBA stride or length".into());
    }
    if pts == u64::MAX || previous.is_some_and(|p| pts <= p) {
        return Err("non-increasing or missing AF01 PTS".into());
    }
    let mut bgra = Vec::new();
    bgra.try_reserve_exact(extent.bytes())?;
    bgra.resize(extent.bytes(), 0);
    reader.read_exact(&mut bgra)?;
    // AF01 is packed RGBA; Vulkan and the original NPU path expect BGRA.
    for px in bgra.chunks_exact_mut(4) {
        px.swap(0, 2);
    }
    Ok(Frame {
        geometry,
        pts,
        bgra,
    })
}

impl Geometry {
    pub fn extent(self) -> Result<ally_vulkan_native::FrameExtent> {
        ally_vulkan_native::FrameExtent::new(self.width, self.height)
    }
}

pub fn require_eof(reader: &mut impl Read) -> Result<()> {
    match reader.read_exact(&mut [0u8; 1]) {
        Err(err) if err.kind() == std::io::ErrorKind::UnexpectedEof => Ok(()),
        Ok(()) => Err("unexpected trailing AF01 input".into()),
        Err(err) => Err(err.into()),
    }
}

pub fn write_packet(writer: &mut dyn Write, packet: &Packet<'_>) -> Result<()> {
    let extent = packet.geometry.extent()?;
    if packet.bgra.len() != extent.bytes()
        || packet.pts == u64::MAX
        || packet.generation == 0
        || packet.first == 0
        || match packet.kind {
            Kind::Real => packet.first != packet.second,
            Kind::Generated => packet.first >= packet.second,
        }
    {
        return Err("invalid AF02 output packet".into());
    }
    let mut h = [0u8; 64];
    h[..8].copy_from_slice(b"AF02RGBA");
    h[8..10].copy_from_slice(
        &(if packet.kind == Kind::Real {
            1u16
        } else {
            2u16
        })
        .to_le_bytes(),
    );
    for (i, n) in [
        packet.geometry.width,
        packet.geometry.height,
        packet.geometry.width * 4,
        extent.bytes() as u32,
    ]
    .into_iter()
    .enumerate()
    {
        h[12 + i * 4..16 + i * 4].copy_from_slice(&n.to_le_bytes());
    }
    for (i, n) in [packet.pts, packet.generation, packet.first, packet.second]
        .into_iter()
        .enumerate()
    {
        h[32 + i * 8..40 + i * 8].copy_from_slice(&n.to_le_bytes());
    }
    writer.write_all(&h)?;
    // No extra image-sized allocation; explicitly convert from BGRA to RGBA.
    let mut scratch = [0u8; 64 * 1024];
    for chunk in packet.bgra.chunks(scratch.len()) {
        let out = &mut scratch[..chunk.len()];
        out.copy_from_slice(chunk);
        for px in out.chunks_exact_mut(4) {
            px.swap(0, 2);
        }
        writer.write_all(out)?;
    }
    writer.flush()?;
    Ok(())
}
