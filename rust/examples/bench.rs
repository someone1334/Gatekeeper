use std::{
    error::Error,
    fs,
    hint::black_box,
    io::{self, BufRead, Write},
    sync::atomic::{AtomicUsize, Ordering},
    thread,
    time::Instant,
};

use gatekeeper::{matcher::TermMatcher, ocr::Ocr, reader::Reader};
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Request {
    Tesseract(String),
    Read(String),
    Batch(Vec<String>),
    Check(Vec<String>),
    Time(Vec<String>, u32),
}

fn main() -> Result<(), Box<dyn Error>> {
    let terms = concat!(env!("CARGO_MANIFEST_DIR"), "/../bannedterms.json");
    let started = Instant::now();
    let matcher = TermMatcher::from_file(terms)?;
    let matcher_load = started.elapsed().as_secs_f64();
    let started = Instant::now();
    let reader = Reader::new();
    let reader_load = started.elapsed().as_secs_f64();
    let mut tesseract = Ocr::new()?;
    reply(&json!({"matcherLoad": matcher_load, "readerLoad": reader_load}))?;

    for line in io::stdin().lock().lines() {
        let answer = match serde_json::from_str(&line?)? {
            Request::Tesseract(path) => {
                let bytes = fs::read(path)?;
                let started = Instant::now();
                let text = tesseract.extract_text(&bytes)?;
                json!({"seconds": started.elapsed().as_secs_f64(), "text": text})
            }
            Request::Read(path) => {
                let bytes = fs::read(path)?;
                let started = Instant::now();
                let text = reader.extract_text(&bytes)?;
                json!({"seconds": started.elapsed().as_secs_f64(), "text": text})
            }
            Request::Batch(paths) => {
                let images = paths.iter().map(fs::read).collect::<Result<Vec<_>, _>>()?;
                let next = AtomicUsize::new(0);
                let started = Instant::now();
                thread::scope(|scope| {
                    for _ in 0..2 {
                        scope.spawn(|| {
                            while let Some(bytes) = images.get(next.fetch_add(1, Ordering::Relaxed))
                            {
                                reader
                                    .extract_text(bytes)
                                    .expect("image should be readable");
                            }
                        });
                    }
                });
                json!({"seconds": started.elapsed().as_secs_f64()})
            }
            Request::Check(texts) => texts
                .iter()
                .map(|text| {
                    let result = matcher.check(text);
                    json!([result.strong, result.weak, result.action, result.flagged])
                })
                .collect::<Value>(),
            Request::Time(texts, repeats) => {
                let started = Instant::now();
                for _ in 0..repeats {
                    for text in &texts {
                        black_box(matcher.check(black_box(text)));
                    }
                }
                json!({"seconds": started.elapsed().as_secs_f64()})
            }
        };
        reply(&answer)?;
    }
    Ok(())
}

fn reply(value: &Value) -> io::Result<()> {
    let mut stdout = io::stdout().lock();
    writeln!(stdout, "{value}")?;
    stdout.flush()
}
