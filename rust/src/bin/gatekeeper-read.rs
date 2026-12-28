use std::{
    error::Error,
    io::{self, Read, Write},
    process::ExitCode,
};

use gatekeeper::reader::Reader;

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let mut bytes = Vec::new();
    io::stdin().read_to_end(&mut bytes)?;
    let text = Reader::new().extract_text(&bytes)?;
    io::stdout().write_all(text.as_bytes())?;
    Ok(())
}
