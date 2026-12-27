import json
import re
from dataclasses import dataclass


def buildPattern(term, wordStartOnly):
    words = term.split()
    joined = r"\s*".join(re.escape(word) for word in words)
    if wordStartOnly:
        joined = rf"(?<!\w){joined}"
    spaced = r"\s+".join(re.escape(letter) for letter in "".join(words))
    return re.compile(rf"{joined}|(?<!\w){spaced}(?!\w)")


@dataclass(frozen=True)
class MatchResult:
    strong: list[str]
    weak: list[str]
    action: list[str]
    flagged: bool

    @property
    def terms(self):
        return self.strong + self.weak


class TermMatcher:
    def __init__(self, strong, weak, weakThreshold, action=None):
        if type(weakThreshold) is not int or weakThreshold < 1:
            raise ValueError("weakThreshold must be a whole number of 1 or more")
        self.strong = self._compile("strong", strong, wordStartOnly=False)
        self.weak = self._compile("weak", weak, wordStartOnly=True)
        self.action = self._compile(
            "action", [] if action is None else action, wordStartOnly=True
        )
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
            terms.get("action", []),
        )

    def __len__(self):
        return len(self.strong) + len(self.weak) + len(self.action)

    def check(self, text):
        text = text.lower()
        strong = [term for term, pattern in self.strong.items() if pattern.search(text)]
        weak = [term for term, pattern in self.weak.items() if pattern.search(text)]
        action = [term for term, pattern in self.action.items() if pattern.search(text)]
        enoughWeak = len(weak) >= self.weakThreshold
        flagged = bool(strong) or (enoughWeak and (bool(action) or not self.action))
        return MatchResult(strong, weak, action, flagged)
