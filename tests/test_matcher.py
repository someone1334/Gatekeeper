import os
import unittest

from matcher import TermMatcher

matcher = TermMatcher.fromFile(
    os.path.join(os.path.dirname(__file__), "..", "bannedterms.json")
)


class MatcherTests(unittest.TestCase):
    def testStrongTermsMatchAlone(self):
        for text in ("MrBeast", "MR BEAST", "mrbeast6000.com", "m r b e a s t"):
            self.assertEqual(matcher.findTerms(text), ["mr beast"], text)

    def testStrongPhrasesMatchAlone(self):
        for text, term in (
            ("Get FREE NITRO now", "free nitro"),
            ("10% rakeback", "rakeback"),
            ("Withdrawal successful!", "withdrawal success"),
        ):
            self.assertIn(term, matcher.findTerms(text))

    def testScamPageMatches(self):
        found = matcher.findTerms("Claim your BONUS, then withdraw to your wallet")
        self.assertCountEqual(found, ["claim", "bonus", "withdraw", "wallet"])

    def testOrdinaryTextIsIgnored(self):
        for text in (
            "an upbeat song",
            "What is your address?",
            "bank address",
            "Bank app: balance 20, last deposit 5",
            "Ethernet window, better solution",
            "since nat 20",
            "to be at the bank",
            "",
        ):
            self.assertEqual(matcher.findTerms(text), [], text)

    def testRepeatsOfOneWeakTermDoNotAddUp(self):
        self.assertEqual(matcher.findTerms("bank bank bank bank"), [])

    def testTermsAreCleanedUp(self):
        self.assertEqual(
            TermMatcher([" Free  NITRO "], [], 1).findTerms("free nitro"),
            ["free nitro"],
        )

    def testBadConfigIsRejected(self):
        for arguments in (([""], [], 1), ("abc", [], 1), ([], [], 0), ([], [], "3")):
            with self.assertRaises(ValueError):
                TermMatcher(*arguments)
