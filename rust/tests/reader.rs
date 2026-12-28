use std::{
    fs,
    io::Cursor,
    path::Path,
    time::{Duration, Instant},
};

use gatekeeper::{
    decode::{DecodeError, decode},
    matcher::TermMatcher,
    reader::Reader,
};
use image::{DynamicImage, GrayImage, ImageFormat, Luma, Rgb, RgbImage, Rgba, RgbaImage};

fn root() -> &'static Path {
    Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/.."))
}

fn png(image: impl Into<DynamicImage>) -> Vec<u8> {
    let mut bytes = Cursor::new(Vec::new());
    image.into().write_to(&mut bytes, ImageFormat::Png).unwrap();
    bytes.into_inner()
}

#[test]
fn sample_images_are_sorted_correctly() {
    let matcher = TermMatcher::from_file(root().join("bannedterms.json")).unwrap();
    let reader = Reader::new();
    let mut wrong = Vec::new();
    for (folder, expected) in [
        ("should-flag", true),
        ("should-not-flag", false),
        ("realistic/should-flag", true),
        ("realistic/should-not-flag", false),
    ] {
        for entry in fs::read_dir(root().join("test-images").join(folder)).unwrap() {
            let path = entry.unwrap().path();
            let text = reader.extract_text(&fs::read(&path).unwrap()).unwrap();
            if matcher.check(&text).flagged != expected {
                wrong.push((path, text));
            }
        }
    }
    assert!(wrong.is_empty(), "{wrong:#?}");
}

#[test]
fn reads_lines_in_order() {
    let bytes = fs::read(root().join("test-images/should-not-flag/01-homework.png")).unwrap();
    assert_eq!(
        Reader::new().extract_text(&bytes).unwrap(),
        "Homework\nRead chapters 4 and 5\nAnswer questions 1 to 10\nDue on Monday"
    );
}

#[test]
fn odd_sizes_are_handled() {
    let reader = Reader::new();
    for (width, height) in [
        (0, 0),
        (1, 1),
        (1, 300),
        (300, 1),
        (7, 7),
        (33, 31),
        (3000, 9),
    ] {
        let image = RgbImage::from_fn(width, height, |x, y| {
            Rgb([if (x / 3 + y / 2) % 2 == 0 { 0 } else { 255 }; 3])
        });
        reader.read(&image);
    }
}

#[test]
fn noise_does_not_take_long() {
    let reader = Reader::new();
    for block in [1, 2, 5, 9] {
        let mut state = 1u32;
        let small = GrayImage::from_fn(3000 / block, 2000 / block, |_, _| {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            Luma([(state >> 24) as u8])
        });
        let image = RgbImage::from_fn(3000, 2000, |x, y| {
            let x = (x / block).min(small.width() - 1);
            Rgb([small.get_pixel(x, (y / block).min(small.height() - 1)).0[0]; 3])
        });
        let started = Instant::now();
        let text = reader.read(&image);
        let elapsed = started.elapsed();
        println!("{block}: {elapsed:?}, {} characters", text.len());
        assert!(elapsed < Duration::from_secs(20), "{block}: {elapsed:?}");
    }
}

#[test]
fn huge_images_are_refused() {
    let bytes = png(GrayImage::new(10_000, 5_001));
    assert!(matches!(decode(&bytes), Err(DecodeError::TooLarge { .. })));
}

#[test]
fn damaged_images_are_refused() {
    assert!(matches!(
        decode(b"not an image"),
        Err(DecodeError::Image(_))
    ));
    let bytes = png(GrayImage::new(100, 100));
    assert!(matches!(decode(&bytes[..60]), Err(DecodeError::Image(_))));
}

#[test]
fn transparency_becomes_white() {
    let image = RgbaImage::from_fn(2, 1, |x, _| Rgba([0, 0, 0, if x == 0 { 0 } else { 255 }]));
    let decoded = decode(&png(image)).unwrap();
    assert_eq!(decoded.as_raw(), &[255, 255, 255, 0, 0, 0]);
}
