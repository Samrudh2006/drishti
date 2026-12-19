//! Frames of a portal ScreenCast stream from PipeWire (Linux, `pipewire`
//! feature). The PipeWire loop runs on its own thread and keeps the newest
//! frame; capture takes a copy when it wants one, so a slow model never stalls
//! the compositor and a fast one never queues frames nobody will look at.
//!
//! Only shared-memory buffers in 32-bit RGB layouts are asked for, with no
//! DMA-BUF modifiers, so the compositor falls back to buffers this process can
//! read. A frame that arrives short - normal while a stream is starting - is
//! dropped rather than padded, because a padded frame is a picture the screen
//! never showed.
//!
//! The feature is off for plain builds: it needs libpipewire-0.3 and clang, so
//! it is compiled only where those exist (the Linux CI job and the AppImage).

use std::sync::{Arc, Mutex};

use pipewire as pw;
use pw::properties::properties;
use pw::spa;
use pw::spa::param::video::VideoFormat;
use pw::spa::pod::Pod;

use crate::pixels::PixelFormat;
use crate::portal_dbus::{FrameSource, RawFrame};

/// The newest frame the stream has produced. Written by the loop thread, read
/// by capture, and the lock is held only long enough to move one frame.
type Latest = Arc<Mutex<Option<RawFrame>>>;

pub struct PipeWireFrames {
    latest: Latest,
    stop: pw::channel::Sender<()>,
}

impl FrameSource for PipeWireFrames {
    fn latest(&self) -> Option<RawFrame> {
        self.latest.lock().ok()?.clone()
    }
}

impl Drop for PipeWireFrames {
    fn drop(&mut self) {
        // The loop thread owns the mainloop; asking it to quit is the only way
        // to end it, and a closed stream must not outlive the session.
        let _ = self.stop.send(());
    }
}

fn pipewire<E: std::fmt::Display>(err: E) -> String {
    format!("pipewire: {err}")
}

/// The pixel layout of a video format, or None for one this client will not
/// read: only the two 32-bit RGB orders are understood, and a guess at any
/// other would show the model colours the screen does not have.
fn layout(format: VideoFormat) -> Option<PixelFormat> {
    match format {
        // Little-endian 32-bit words: BGRx bytes are B, G, R, x.
        VideoFormat::BGRx | VideoFormat::BGRA => Some(PixelFormat::BGRX),
        VideoFormat::RGBx | VideoFormat::RGBA => Some(PixelFormat::RGBX),
        _ => None,
    }
}

/// One buffer as a frame, or None when it does not hold a whole one.
///
/// `offset` and `size` are the chunk's, `stride` the row pitch the compositor
/// used (zero meaning "rows are exactly the width"), and the last row only has
/// to be `width` wide, not a whole stride.
fn frame_in(
    data: &[u8],
    offset: usize,
    size: usize,
    stride: i32,
    width: u32,
    height: u32,
    format: PixelFormat,
) -> Option<RawFrame> {
    if width == 0 || height == 0 {
        return None;
    }
    let stride = if stride > 0 {
        stride as usize
    } else {
        width as usize * 4
    };
    let end = offset.saturating_add(size).min(data.len());
    let needed = stride
        .checked_mul(height as usize - 1)?
        .checked_add(width as usize * 4)?;
    (end > offset && end - offset >= needed).then(|| RawFrame {
        width,
        height,
        stride,
        format,
        data: data[offset..end].to_vec(),
    })
}

/// What the stream settled on, as the param_changed callback left it.
struct Negotiated {
    format: Option<PixelFormat>,
    size: [u32; 2],
}

/// The format the stream is asked to produce: raw video in one of the four
/// 32-bit orders, any size up to 8K, up to 30 frames a second.
fn format_pod() -> Option<Vec<u8>> {
    let object = spa::pod::object!(
        spa::utils::SpaTypes::ObjectParamFormat,
        spa::param::ParamType::EnumFormat,
        spa::pod::property!(
            spa::param::format::FormatProperties::MediaType,
            Id,
            spa::param::format::MediaType::Video
        ),
        spa::pod::property!(
            spa::param::format::FormatProperties::MediaSubtype,
            Id,
            spa::param::format::MediaSubtype::Raw
        ),
        spa::pod::property!(
            spa::param::format::FormatProperties::VideoFormat,
            Choice,
            Enum,
            Id,
            VideoFormat::BGRx,
            VideoFormat::BGRx,
            VideoFormat::BGRA,
            VideoFormat::RGBx,
            VideoFormat::RGBA
        ),
        spa::pod::property!(
            spa::param::format::FormatProperties::VideoSize,
            Choice,
            Range,
            Rectangle,
            spa::utils::Rectangle {
                width: 1920,
                height: 1080
            },
            spa::utils::Rectangle { width: 1, height: 1 },
            spa::utils::Rectangle {
                width: 8192,
                height: 8192
            }
        ),
        spa::pod::property!(
            spa::param::format::FormatProperties::VideoFramerate,
            Choice,
            Range,
            Fraction,
            spa::utils::Fraction { num: 5, denom: 1 },
            spa::utils::Fraction { num: 0, denom: 1 },
            spa::utils::Fraction { num: 30, denom: 1 }
        ),
    );
    let values: Vec<u8> = spa::pod::serialize::PodSerializer::serialize(
        std::io::Cursor::new(Vec::new()),
        &spa::pod::Value::Object(object),
    )
    .ok()?
    .0
    .into_inner();
    Some(values)
}

/// The loop thread: connect to the node the portal handed over, stream frames
/// into `shared`, and run until the session drops its `PipeWireFrames`.
///
/// Every failure before the loop starts is reported to the caller through
/// `ready`; after that the thread has nobody to tell, so a stream that dies
/// simply stops producing frames and capture reads the last one it had.
fn serve(
    fd: std::os::fd::OwnedFd,
    node: u32,
    shared: Latest,
    stop_rx: pw::channel::Receiver<()>,
    ready: &std::sync::mpsc::Sender<Result<(), String>>,
) -> Result<(), String> {
    pw::init();
    let mainloop = pw::main_loop::MainLoopRc::new(None).map_err(pipewire)?;
    let context = pw::context::ContextRc::new(&mainloop, None).map_err(pipewire)?;
    let core = context.connect_fd_rc(fd, None).map_err(pipewire)?;
    let stream = pw::stream::StreamBox::new(
        &core,
        "freefall-capture",
        properties! {
            *pw::keys::MEDIA_TYPE => "Video",
            *pw::keys::MEDIA_CATEGORY => "Capture",
            *pw::keys::MEDIA_ROLE => "Screen",
        },
    )
    .map_err(pipewire)?;
    let listener = stream
        .add_local_listener_with_user_data(Negotiated {
            format: None,
            size: [0, 0],
        })
        .param_changed(|_, negotiated, id, param| {
            let Some(param) = param else { return };
            if id != spa::param::ParamType::Format.as_raw() {
                return;
            }
            let mut info = spa::param::video::VideoInfoRaw::default();
            if info.parse(param).is_ok() {
                negotiated.format = layout(info.format());
                negotiated.size = [info.size().width, info.size().height];
            }
        })
        .process(move |stream, negotiated| {
            let Some(format) = negotiated.format else { return };
            let Some(mut buffer) = stream.dequeue_buffer() else {
                return;
            };
            let Some(data) = buffer.datas_mut().first_mut() else {
                return;
            };
            let (offset, size, stride) = {
                let chunk = data.chunk();
                (chunk.offset() as usize, chunk.size() as usize, chunk.stride())
            };
            let Some(bytes) = data.data() else { return };
            let [width, height] = negotiated.size;
            let Some(frame) = frame_in(bytes, offset, size, stride, width, height, format) else {
                return;
            };
            if let Ok(mut latest) = shared.lock() {
                *latest = Some(frame);
            }
        })
        .register()
        .map_err(pipewire)?;
    let values = format_pod().ok_or("pipewire: format pod")?;
    let pod = Pod::from_bytes(&values).ok_or("pipewire: format pod")?;
    let mut params = [pod];
    stream
        .connect(
            spa::utils::Direction::Input,
            Some(node),
            pw::stream::StreamFlags::AUTOCONNECT | pw::stream::StreamFlags::MAP_BUFFERS,
            &mut params,
        )
        .map_err(pipewire)?;
    let quit = mainloop.clone();
    let _stop = stop_rx.attach(mainloop.loop_(), move |_| quit.quit());
    let _listener = listener;
    ready.send(Ok(())).map_err(|_| "pipewire thread ended".to_string())?;
    mainloop.run();
    Ok(())
}

impl PipeWireFrames {
    /// Start reading the stream the portal opened on `fd` and `node`.
    ///
    /// Returns once the stream is connected, so a session that cannot get
    /// frames finds out at start rather than on the first look.
    pub fn start(fd: zbus::zvariant::OwnedFd, node: u32) -> Result<PipeWireFrames, String> {
        let fd: std::os::fd::OwnedFd = fd.into();
        let latest: Latest = Arc::new(Mutex::new(None));
        let (stop, stop_rx) = pw::channel::channel::<()>();
        let (ready, ready_rx) = std::sync::mpsc::channel::<Result<(), String>>();
        let shared = latest.clone();
        std::thread::Builder::new()
            .name("freefall-pipewire".into())
            .spawn(move || {
                if let Err(e) = serve(fd, node, shared, stop_rx, &ready) {
                    let _ = ready.send(Err(e));
                }
            })
            .map_err(|e| format!("pipewire thread: {e}"))?;
        ready_rx.recv().map_err(|_| "pipewire thread ended".to_string())??;
        Ok(PipeWireFrames { latest, stop })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_two_rgb_orders_are_read() {
        assert_eq!(layout(VideoFormat::BGRx), Some(PixelFormat::BGRX));
        assert_eq!(layout(VideoFormat::BGRA), Some(PixelFormat::BGRX));
        assert_eq!(layout(VideoFormat::RGBx), Some(PixelFormat::RGBX));
        assert_eq!(layout(VideoFormat::RGBA), Some(PixelFormat::RGBX));
        assert_eq!(
            layout(VideoFormat::I420),
            None,
            "a planar format is not a frame we can read"
        );
    }

    #[test]
    fn a_whole_buffer_is_a_frame() {
        let data: Vec<u8> = (0..64).collect();
        let frame = frame_in(&data, 0, 64, 8, 2, 4, PixelFormat::BGRX).unwrap();
        assert_eq!((frame.width, frame.height, frame.stride), (2, 4, 8));
        assert_eq!(frame.data.len(), 64);
    }

    #[test]
    fn a_short_buffer_is_dropped_rather_than_padded() {
        // Four rows of two pixels is 4 * 8 = 32 bytes, and the last row only
        // has to be the width: 3 * 8 + 2 * 4 = 32 is the smallest full frame.
        let data = vec![0u8; 32];
        assert!(frame_in(&data, 0, 32, 8, 2, 4, PixelFormat::BGRX).is_some());
        assert!(frame_in(&data, 0, 31, 8, 2, 4, PixelFormat::BGRX).is_none());
        assert!(frame_in(&data, 0, 0, 8, 2, 4, PixelFormat::BGRX).is_none());
    }

    #[test]
    fn a_stride_of_zero_means_rows_are_the_width() {
        let data = vec![0u8; 32];
        let frame = frame_in(&data, 0, 32, 0, 2, 4, PixelFormat::RGBX).unwrap();
        assert_eq!(frame.stride, 8, "two pixels of four bytes");
    }

    #[test]
    fn a_buffer_that_claims_more_than_it_holds_is_clipped_to_what_it_has() {
        let data = vec![0u8; 40];
        let frame = frame_in(&data, 8, 1000, 8, 2, 4, PixelFormat::BGRX).unwrap();
        assert_eq!(frame.data.len(), 32, "offset 8 to the end of the buffer");
    }

    #[test]
    fn an_empty_frame_is_not_a_frame() {
        let data = vec![0u8; 64];
        assert!(frame_in(&data, 0, 64, 8, 0, 4, PixelFormat::BGRX).is_none());
        assert!(frame_in(&data, 0, 64, 8, 2, 0, PixelFormat::BGRX).is_none());
    }
}
