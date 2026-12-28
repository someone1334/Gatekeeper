#![cfg(feature = "tesseract")]

use std::{fs, path::Path, time::Duration};

use gatekeeper::{
    matcher::TermMatcher,
    ocr::{Ocr, OcrError},
};

const KNOWN_MISSES: [&str; 1] = ["07-streamer-poster.jpg"];

fn root() -> &'static Path {
    Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/.."))
}

#[test]
fn sample_images_are_sorted_correctly() {
    let matcher = TermMatcher::from_file(root().join("bannedterms.json")).unwrap();
    let mut ocr = Ocr::new().unwrap();
    let mut wrong = Vec::new();
    for (folder, expected) in [
        ("should-flag", true),
        ("should-not-flag", false),
        ("realistic/should-flag", true),
        ("realistic/should-not-flag", false),
    ] {
        for entry in fs::read_dir(root().join("test-images").join(folder)).unwrap() {
            let path = entry.unwrap().path();
            let text = ocr.extract_text(&fs::read(&path).unwrap()).unwrap();
            if matcher.check(&text).flagged != expected {
                wrong.push(path.file_name().unwrap().to_string_lossy().into_owned());
            }
        }
    }
    assert_eq!(wrong, KNOWN_MISSES);
}

#[test]
fn slow_scans_are_stopped_and_the_engine_still_works() {
    let bytes = fs::read(root().join("test-images/should-flag/01-mrbeast-giveaway.png")).unwrap();
    let mut ocr = Ocr::with_timeout(Duration::from_millis(1)).unwrap();
    for _ in 0..2 {
        assert!(matches!(ocr.extract_text(&bytes), Err(OcrError::TimedOut)));
    }
}
