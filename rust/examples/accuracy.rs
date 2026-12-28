use std::{collections::BTreeMap, env, error::Error, fs, path::PathBuf};

use gatekeeper::{matcher::TermMatcher, ocr::Ocr, reader::Reader};

fn words_found(truth: &str, text: &str) -> (usize, usize) {
    let mut read: Vec<&str> = text.split_whitespace().collect();
    let words = truth.split_whitespace();
    let total = words.clone().count();
    let found = words.filter(|word| {
        let position = read.iter().position(|other| other == word);
        position.map(|index| read.swap_remove(index)).is_some()
    });
    (found.count(), total)
}

fn main() -> Result<(), Box<dyn Error>> {
    let folder = PathBuf::from(env::args_os().nth(1).ok_or("pass the image folder")?);
    let truth: BTreeMap<String, String> =
        serde_json::from_str(&fs::read_to_string(folder.join("truth.json"))?)?;
    let matcher =
        TermMatcher::from_file(concat!(env!("CARGO_MANIFEST_DIR"), "/../bannedterms.json"))?;
    let reader = Reader::new();
    let mut tesseract = Ocr::new()?;
    let mut read = |name: &str, bytes: &[u8]| -> Result<String, Box<dyn Error>> {
        Ok(match name {
            "Own reader" => reader.extract_text(bytes)?,
            _ => tesseract.extract_text(bytes)?,
        })
    };
    println!(
        "{:24}{:>8}{:>8}{:>14}",
        "", "words", "missed", "false alarms"
    );
    for name in ["Own reader", "Tesseract"] {
        let mut kinds: BTreeMap<&str, [usize; 6]> = BTreeMap::new();
        for (file, truth) in &truth {
            let text = read(name, &fs::read(folder.join(file))?)?;
            let (found, total) = words_found(truth, &text);
            let flagged = matcher.check(&text).flagged;
            let scam = matcher.check(truth).flagged;
            let results = [
                found,
                total,
                scam.into(),
                (scam && !flagged).into(),
                (!scam).into(),
                (!scam && flagged).into(),
            ];
            let kind = file.split_once('-').map_or("all", |(kind, _)| kind);
            for kind in [kind, "total"] {
                let sums = kinds.entry(kind).or_default();
                sums.iter_mut().zip(results).for_each(|(sum, n)| *sum += n);
            }
            if scam != flagged && env::var_os("SHOW_WRONG").is_some() {
                eprintln!("{name} {file} {text:?}");
            }
        }
        for (kind, [found, total, scams, missed, others, flagged]) in kinds {
            println!(
                "{:24}{:7.1}%{:>8}{:>14}",
                format!("{name}, {kind}"),
                100.0 * found as f64 / total as f64,
                format!("{missed}/{scams}"),
                format!("{flagged}/{others}"),
            );
        }
    }
    Ok(())
}
