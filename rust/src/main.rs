use std::{env, error::Error, fs, path::PathBuf, process::ExitCode};

use gatekeeper::{matcher::TermMatcher, reader::Reader};

fn main() -> ExitCode {
    let mut arguments = env::args_os().skip(1).map(PathBuf::from);
    let Some(terms) = arguments.next() else {
        eprintln!("Usage: gatekeeper <bannedterms.json> <image>...");
        return ExitCode::FAILURE;
    };
    match run(terms, arguments) {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(error) => {
            eprintln!("Error: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run(terms: PathBuf, images: impl Iterator<Item = PathBuf>) -> Result<bool, Box<dyn Error>> {
    let matcher = TermMatcher::from_file(terms)?;
    let reader = Reader::new();
    let mut all_read = true;
    for path in images {
        let text = fs::read(&path)
            .map_err(Box::<dyn Error>::from)
            .and_then(|bytes| Ok(reader.extract_text(&bytes)?));
        match text {
            Ok(text) => {
                let result = matcher.check(&text);
                println!(
                    "{}: {}\n  strong: {}\n  weak: {} ({} of {} needed)\n  action: {}",
                    path.display(),
                    if result.flagged { "FLAGGED" } else { "ok" },
                    result.strong.join(", "),
                    result.weak.join(", "),
                    result.weak.len(),
                    matcher.weak_threshold(),
                    result.action.join(", "),
                );
            }
            Err(error) => {
                eprintln!("{}: {error}", path.display());
                all_read = false;
            }
        }
    }
    Ok(all_read)
}
