use std::{
    error::Error,
    ffi::CStr,
    fmt,
    ptr::{self, NonNull},
    time::{Duration, Instant},
};

use image::RgbImage;

use crate::decode::{DecodeError, decode};

pub const OCR_TIMEOUT: Duration = Duration::from_secs(30);

mod ffi {
    use std::ffi::{c_char, c_int, c_uchar};

    #[repr(C)]
    pub struct Api {
        _private: [u8; 0],
    }

    #[repr(C)]
    pub struct Monitor {
        _private: [u8; 0],
    }

    pub const PSM_AUTO: c_int = 3;

    unsafe extern "C" {
        pub fn TessBaseAPICreate() -> *mut Api;
        pub fn TessBaseAPIDelete(api: *mut Api);
        pub fn TessBaseAPIInit3(
            api: *mut Api,
            data_path: *const c_char,
            language: *const c_char,
        ) -> c_int;
        pub fn TessBaseAPISetVariable(
            api: *mut Api,
            name: *const c_char,
            value: *const c_char,
        ) -> c_int;
        pub fn TessBaseAPISetPageSegMode(api: *mut Api, mode: c_int);
        pub fn TessBaseAPISetImage(
            api: *mut Api,
            data: *const c_uchar,
            width: c_int,
            height: c_int,
            bytes_per_pixel: c_int,
            bytes_per_line: c_int,
        );
        pub fn TessBaseAPIRecognize(api: *mut Api, monitor: *mut Monitor) -> c_int;
        pub fn TessBaseAPIGetUTF8Text(api: *mut Api) -> *mut c_char;
        pub fn TessBaseAPIClear(api: *mut Api);
        pub fn TessDeleteText(text: *const c_char);
        pub fn TessMonitorCreate() -> *mut Monitor;
        pub fn TessMonitorDelete(monitor: *mut Monitor);
        pub fn TessMonitorSetDeadlineMSecs(monitor: *mut Monitor, deadline: c_int);
    }
}

#[derive(Debug)]
pub enum OcrError {
    Init,
    Decode(DecodeError),
    TimedOut,
    Failed,
}

impl fmt::Display for OcrError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Init => write!(f, "could not load Tesseract's English language data"),
            Self::Decode(error) => error.fmt(f),
            Self::TimedOut => write!(f, "reading the image took too long"),
            Self::Failed => write!(f, "Tesseract could not process the image"),
        }
    }
}

impl Error for OcrError {}

impl From<DecodeError> for OcrError {
    fn from(error: DecodeError) -> Self {
        Self::Decode(error)
    }
}

pub struct Ocr {
    api: NonNull<ffi::Api>,
    timeout: Duration,
}

unsafe impl Send for Ocr {}

impl Ocr {
    pub fn new() -> Result<Self, OcrError> {
        Self::with_timeout(OCR_TIMEOUT)
    }

    pub fn with_timeout(timeout: Duration) -> Result<Self, OcrError> {
        unsafe {
            let api = NonNull::new(ffi::TessBaseAPICreate()).ok_or(OcrError::Init)?;
            let ocr = Self { api, timeout };
            if ffi::TessBaseAPIInit3(api.as_ptr(), ptr::null(), c"eng".as_ptr()) != 0 {
                return Err(OcrError::Init);
            }
            ffi::TessBaseAPISetVariable(
                api.as_ptr(),
                c"debug_file".as_ptr(),
                c"/dev/null".as_ptr(),
            );
            ffi::TessBaseAPISetPageSegMode(api.as_ptr(), ffi::PSM_AUTO);
            Ok(ocr)
        }
    }

    pub fn extract_text(&mut self, bytes: &[u8]) -> Result<String, OcrError> {
        self.recognize(&decode(bytes)?)
    }

    pub fn recognize(&mut self, image: &RgbImage) -> Result<String, OcrError> {
        let api = self.api.as_ptr();
        let size = |value: u32| i32::try_from(value).map_err(|_| OcrError::Failed);
        let (width, height) = (size(image.width())?, size(image.height())?);
        let bytes_per_line = width.checked_mul(3).ok_or(OcrError::Failed)?;
        if width == 0 || height == 0 {
            return Err(OcrError::Failed);
        }
        unsafe {
            ffi::TessBaseAPISetImage(
                api,
                image.as_raw().as_ptr(),
                width,
                height,
                3,
                bytes_per_line,
            );
            let monitor = ffi::TessMonitorCreate();
            let deadline = i32::try_from(self.timeout.as_millis()).unwrap_or(i32::MAX);
            ffi::TessMonitorSetDeadlineMSecs(monitor, deadline);
            let started = Instant::now();
            let status = ffi::TessBaseAPIRecognize(api, monitor);
            ffi::TessMonitorDelete(monitor);
            let result = if status == 0 {
                let text = ffi::TessBaseAPIGetUTF8Text(api);
                if text.is_null() {
                    Err(OcrError::Failed)
                } else {
                    let copied = CStr::from_ptr(text).to_string_lossy().into_owned();
                    ffi::TessDeleteText(text);
                    Ok(copied)
                }
            } else if started.elapsed() >= self.timeout {
                Err(OcrError::TimedOut)
            } else {
                Err(OcrError::Failed)
            };
            ffi::TessBaseAPIClear(api);
            result
        }
    }
}

impl Drop for Ocr {
    fn drop(&mut self) {
        unsafe { ffi::TessBaseAPIDelete(self.api.as_ptr()) }
    }
}
