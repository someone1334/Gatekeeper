mod finder;
mod network;

use image::RgbImage;

use crate::decode::{DecodeError, decode};
use finder::{Gray, Line, find_lines, scales};
use network::Network;

const MIN_CONFIDENCE: f32 = 0.6;

pub struct Reader {
    network: Network,
}

impl Default for Reader {
    fn default() -> Self {
        Self::new()
    }
}

impl Reader {
    pub fn new() -> Self {
        Self {
            network: Network::new(),
        }
    }

    pub fn extract_text(&self, bytes: &[u8]) -> Result<String, DecodeError> {
        Ok(self.read(&decode(bytes)?))
    }

    pub fn read(&self, image: &RgbImage) -> String {
        if image.is_empty() {
            return String::new();
        }
        let gray = Gray {
            width: image.width() as usize,
            height: image.height() as usize,
            pixels: image
                .pixels()
                .map(|pixel| {
                    let [r, g, b] = pixel.0.map(u32::from);
                    ((r * 77 + g * 150 + b * 29) >> 8) as u8
                })
                .collect(),
        };
        let scales = scales(gray);
        let mut found = Vec::new();
        for line in find_lines(&scales) {
            let reading = self.network.read(&line.cut_out(&scales));
            if reading.confidence >= MIN_CONFIDENCE && !reading.text.trim().is_empty() {
                found.push((line, reading));
            }
        }
        let score = |reading: &network::Reading| {
            let letters = reading.text.chars().filter(|c| c.is_alphanumeric()).count();
            (reading.confidence - 0.5) * letters as f32
        };
        found.sort_by(|a, b| score(&b.1).total_cmp(&score(&a.1)));
        let mut kept: Vec<(Line, network::Reading)> = Vec::new();
        for (line, reading) in found {
            if !kept.iter().any(|(other, _)| other.covers(&line)) {
                kept.push((line, reading));
            }
        }
        kept.sort_by(|(a, _), (b, _)| {
            let ([left, top, ..], [other_left, other_top, ..]) = (a.bounds(), b.bounds());
            top.total_cmp(&other_top).then(left.total_cmp(&other_left))
        });
        let lines: Vec<&str> = kept
            .iter()
            .map(|(_, reading)| reading.text.trim())
            .collect();
        lines.join("\n")
    }
}
