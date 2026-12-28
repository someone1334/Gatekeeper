use std::{error::Error, fmt, fs, path::Path};

use serde::Deserialize;

#[derive(Debug)]
pub enum TermsError {
    Read(std::io::Error),
    Parse(serde_json::Error),
    EmptyTerm(&'static str),
    BadThreshold,
}

impl fmt::Display for TermsError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(error) => write!(f, "could not read the banned terms: {error}"),
            Self::Parse(error) => write!(f, "invalid banned terms: {error}"),
            Self::EmptyTerm(name) => write!(f, "{name} must be a list of non-empty strings"),
            Self::BadThreshold => write!(f, "weakThreshold must be a whole number of 1 or more"),
        }
    }
}

impl Error for TermsError {}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Terms {
    #[serde(default)]
    pub strong: Vec<String>,
    #[serde(default)]
    pub weak: Vec<String>,
    #[serde(default)]
    pub action: Option<Vec<String>>,
    #[serde(default = "default_threshold")]
    pub weak_threshold: usize,
}

fn default_threshold() -> usize {
    3
}

#[derive(Debug, PartialEq, Eq)]
pub struct MatchResult<'a> {
    pub strong: Vec<&'a str>,
    pub weak: Vec<&'a str>,
    pub action: Vec<&'a str>,
    pub flagged: bool,
}

struct Term {
    name: String,
    first: char,
    words: Vec<String>,
}

impl Term {
    fn is_in(&self, text: &str, word_start_only: bool) -> bool {
        text.match_indices(self.first).any(|(start, _)| {
            let at_word_start = !text[..start].chars().next_back().is_some_and(is_word);
            let text = &text[start..];
            ((at_word_start || !word_start_only) && self.starts(text))
                || (at_word_start && self.starts_spelled_out(text))
        })
    }

    fn starts(&self, mut text: &str) -> bool {
        self.words.iter().all(|word| {
            let rest = text
                .trim_start_matches(is_space)
                .strip_prefix(word.as_str());
            text = rest.unwrap_or_default();
            rest.is_some()
        })
    }

    fn starts_spelled_out(&self, text: &str) -> bool {
        let mut rest = text;
        for (index, letter) in self.words.iter().flat_map(|word| word.chars()).enumerate() {
            let trimmed = rest.trim_start_matches(is_space);
            if index > 0 && trimmed.len() == rest.len() {
                return false;
            }
            match trimmed.strip_prefix(letter) {
                Some(after) => rest = after,
                None => return false,
            }
        }
        !rest.starts_with(is_word)
    }
}

fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\x1c'..='\x1f').contains(&c)
}

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

struct TermList {
    terms: Vec<Term>,
    word_start_only: bool,
}

impl TermList {
    fn new(list: &'static str, raw: &[String], word_start_only: bool) -> Result<Self, TermsError> {
        let mut terms: Vec<Term> = Vec::new();
        for term in raw {
            let words: Vec<String> = term
                .to_lowercase()
                .split(is_space)
                .filter(|word| !word.is_empty())
                .map(String::from)
                .collect();
            let name = words.join(" ");
            let first = name.chars().next().ok_or(TermsError::EmptyTerm(list))?;
            if !terms.iter().any(|term| term.name == name) {
                terms.push(Term { name, first, words });
            }
        }
        Ok(Self {
            terms,
            word_start_only,
        })
    }

    fn find(&self, text: &str) -> Vec<&str> {
        self.terms
            .iter()
            .filter(|term| term.is_in(text, self.word_start_only))
            .map(|term| term.name.as_str())
            .collect()
    }
}

pub struct TermMatcher {
    strong: TermList,
    weak: TermList,
    action: TermList,
    weak_threshold: usize,
}

impl TermMatcher {
    pub fn new(terms: &Terms) -> Result<Self, TermsError> {
        if terms.weak_threshold < 1 {
            return Err(TermsError::BadThreshold);
        }
        Ok(Self {
            strong: TermList::new("strong", &terms.strong, false)?,
            weak: TermList::new("weak", &terms.weak, true)?,
            action: TermList::new("action", terms.action.as_deref().unwrap_or_default(), true)?,
            weak_threshold: terms.weak_threshold,
        })
    }

    pub fn from_json(json: &str) -> Result<Self, TermsError> {
        Self::new(&serde_json::from_str(json).map_err(TermsError::Parse)?)
    }

    pub fn from_file(path: impl AsRef<Path>) -> Result<Self, TermsError> {
        Self::from_json(&fs::read_to_string(path).map_err(TermsError::Read)?)
    }

    pub fn weak_threshold(&self) -> usize {
        self.weak_threshold
    }

    pub fn check(&self, text: &str) -> MatchResult<'_> {
        let text = text.to_lowercase();
        let strong = self.strong.find(&text);
        let weak = self.weak.find(&text);
        let action = self.action.find(&text);
        let enough_weak = weak.len() >= self.weak_threshold;
        let has_action = !action.is_empty() || self.action.terms.is_empty();
        MatchResult {
            flagged: !strong.is_empty() || (enough_weak && has_action),
            strong,
            weak,
            action,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn matcher() -> TermMatcher {
        TermMatcher::from_file(concat!(env!("CARGO_MANIFEST_DIR"), "/../bannedterms.json")).unwrap()
    }

    fn custom(json: &str) -> TermMatcher {
        TermMatcher::from_json(json).unwrap()
    }

    #[test]
    fn strong_terms_match_alone() {
        let matcher = matcher();
        for (text, term) in [
            ("MrBeast", "mr beast"),
            ("MR BEAST", "mr beast"),
            ("mrbeast6000.com", "mr beast"),
            ("m r b e a s t", "mr beast"),
            ("Get FREE NITRO now", "free nitro"),
            ("10% rakeback", "rakeback"),
            ("Withdrawal successful!", "withdrawal success"),
        ] {
            let result = matcher.check(text);
            assert_eq!(result.strong, [term], "{text}");
            assert!(result.flagged, "{text}");
        }
    }

    #[test]
    fn scam_page_matches() {
        let matcher = matcher();
        let result = matcher.check("Claim your BONUS, then withdraw to your wallet");
        assert_eq!(result.weak, ["withdraw", "wallet", "bonus", "claim"]);
        assert!(result.flagged);
    }

    #[test]
    fn ordinary_text_is_ignored() {
        let matcher = matcher();
        for text in [
            "an upbeat song",
            "What is your address?",
            "bank address",
            "Bank app: balance 20, last deposit 5",
            "Ethernet window, better solution",
            "since nat 20",
            "to be at the bank",
            "",
        ] {
            assert!(!matcher.check(text).flagged, "{text}");
        }
    }

    #[test]
    fn news_about_scams_is_ignored() {
        let matcher = matcher();
        for text in [
            "Bitcoin and ethereum fall, USDT holds its peg, wallet makers unaffected",
            "Banks warn of fake crypto giveaway posts that promise a reward \
             for a small deposit to a wallet",
        ] {
            let result = matcher.check(text);
            assert!(result.weak.len() >= matcher.weak_threshold(), "{text}");
            assert!(!result.flagged, "{text}");
        }
    }

    #[test]
    fn weak_terms_with_an_action_phrase_match() {
        let matcher = matcher();
        for text in [
            "Crypto airdrop: connect your wallet, get USDT",
            "Casino bonus: enter promo code, withdraw to your wallet",
        ] {
            assert!(matcher.check(text).flagged, "{text}");
        }
    }

    #[test]
    fn action_phrases_are_optional() {
        for (json, flagged) in [
            (r#"{"weak": ["bank"], "weakThreshold": 1}"#, true),
            (
                r#"{"weak": ["bank"], "weakThreshold": 1, "action": null}"#,
                true,
            ),
            (
                r#"{"weak": ["bank"], "weakThreshold": 1, "action": ["pay"]}"#,
                false,
            ),
        ] {
            assert_eq!(custom(json).check("bank").flagged, flagged, "{json}");
        }
    }

    #[test]
    fn repeats_of_one_weak_term_do_not_add_up() {
        let matcher = matcher();
        let result = matcher.check("bank bank bank bank");
        assert_eq!(result.weak, ["bank"]);
        assert!(!result.flagged);
    }

    #[test]
    fn terms_are_cleaned_up() {
        let matcher = custom(r#"{"strong": [" Free  NITRO ", "free nitro", "c++"]}"#);
        assert_eq!(
            matcher.check("free nitro c++").strong,
            ["free nitro", "c++"]
        );
    }

    #[test]
    fn spacing_and_word_edges() {
        let matcher = custom(r#"{"strong": ["aa b"], "weak": ["bank"], "weakThreshold": 1}"#);
        for (text, expected) in [
            ("aaa b", true),
            ("aaab", true),
            ("a a b", true),
            ("a a\n\x1cb!", true),
            ("a ab", false),
            ("xa a b", false),
            ("a a bx", false),
            ("aa-b", false),
            ("a", false),
            ("banks", true),
            ("éb a n k", false),
            ("embank", false),
            ("_bank", false),
            ("(b a n k)", true),
        ] {
            assert_eq!(matcher.check(text).flagged, expected, "{text:?}");
        }
    }

    #[test]
    fn bad_config_is_rejected() {
        for json in [
            r#"{"strong": [""]}"#,
            r#"{"strong": [" "]}"#,
            r#"{"strong": "abc"}"#,
            r#"{"strong": null}"#,
            r#"{"weakThreshold": 0}"#,
            r#"{"weakThreshold": "3"}"#,
            r#"{"weakThreshold": 1.5}"#,
            r#"{"weakThreshold": true}"#,
            r#"{"action": "abc"}"#,
        ] {
            assert!(TermMatcher::from_json(json).is_err(), "{json}");
        }
    }
}
