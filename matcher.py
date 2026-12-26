import json
import re


def buildPattern(term, wordStartOnly):
    """Match a term with flexible spacing, or fully letter-spaced ("c a s i n o")."""
    words = term.split()
    joined = r"\s*".join(re.escape(word) for word in words)
    if wordStartOnly:
        joined = rf"(?<!\w){joined}"
    spaced = r"\s+".join(re.escape(letter) for letter in "".join(words))
    return re.compile(rf"{joined}|(?<!\w){spaced}(?!\w)")


class TermMatcher:
    """Decides whether OCR text looks like a scam.

    One strong term is enough, anywhere in the text. Weak terms are ordinary
    words, so they only match at the start of a word, and `weakThreshold`
    different ones have to appear together.
    """

    def __init__(self, strong, weak, weakThreshold):
        if type(weakThreshold) is not int or weakThreshold < 1:
            raise ValueError("weakThreshold must be a whole number of 1 or more")
        self.strong = self._compile("strong", strong, wordStartOnly=False)
        self.weak = self._compile("weak", weak, wordStartOnly=True)
        self.weakThreshold = weakThreshold

    @staticmethod
    def _compile(name, terms, wordStartOnly):
        if not isinstance(terms, list) or not all(
            isinstance(term, str) and term.strip() for term in terms
        ):
            raise ValueError(f"{name} must be a list of non-empty strings")
        cleaned = dict.fromkeys(" ".join(term.lower().split()) for term in terms)
        return {term: buildPattern(term, wordStartOnly) for term in cleaned}

    @classmethod
    def fromFile(cls, path):
        with open(path, encoding="utf-8") as termsFile:
            terms = json.load(termsFile)
        if not isinstance(terms, dict):
            raise ValueError(
                'expected an object with "strong", "weak" and "weakThreshold"'
            )
        return cls(
            terms.get("strong", []),
            terms.get("weak", []),
            terms.get("weakThreshold", 3),
        )

    def __len__(self):
        return len(self.strong) + len(self.weak)

    def findTerms(self, text):
        """Return the terms that got the text flagged, or [] if it is fine."""
        text = text.lower()
        strong = [term for term, pattern in self.strong.items() if pattern.search(text)]
        weak = [term for term, pattern in self.weak.items() if pattern.search(text)]
        if strong or len(weak) >= self.weakThreshold:
            return strong + weak
        return []
