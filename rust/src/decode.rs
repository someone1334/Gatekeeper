use std::{error::Error, fmt, io::Cursor};

use image::{DynamicImage, ImageDecoder, ImageError, ImageReader, RgbImage};

pub const MAX_IMAGE_PIXELS: u64 = 50_000_000;

#[derive(Debug)]
pub enum DecodeError {
    Image(ImageError),
    TooLarge { width: u32, height: u32 },
}

impl fmt::Display for DecodeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Image(error) => write!(f, "could not read the image: {error}"),
            Self::TooLarge { width, height } => {
                write!(f, "image is too large to scan ({width}x{height})")
            }
        }
    }
}

impl Error for DecodeError {}

impl From<ImageError> for DecodeError {
    fn from(error: ImageError) -> Self {
        Self::Image(error)
    }
}

pub fn decode(bytes: &[u8]) -> Result<RgbImage, DecodeError> {
    let decoder = ImageReader::new(Cursor::new(bytes))
        .with_guessed_format()
        .map_err(ImageError::IoError)?
        .into_decoder()?;
    let (width, height) = decoder.dimensions();
    if u64::from(width) * u64::from(height) > MAX_IMAGE_PIXELS {
        return Err(DecodeError::TooLarge { width, height });
    }
    let image = DynamicImage::from_decoder(decoder)?;
    if !image.color().has_alpha() {
        return Ok(image.into_rgb8());
    }
    let rgba = image.into_rgba8();
    let mut rgb = RgbImage::new(width, height);
    for (source, target) in rgba.pixels().zip(rgb.pixels_mut()) {
        let [r, g, b, a] = source.0.map(u32::from);
        target.0 = [r, g, b].map(|c| ((c * a + 255 * (255 - a) + 127) / 255) as u8);
    }
    Ok(rgb)
}
