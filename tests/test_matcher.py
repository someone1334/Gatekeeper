import os
import unittest

from matcher import TermMatcher

matcher = TermMatcher.fromFile(
    os.path.join(os.path.dirname(__file__), "..", "bannedterms.json")
)


class MatcherTests(unittest.TestCase):
    def testStrongTermsMatchAlone(self):
        for text in ("MrBeast", "MR BEAST", "mrbeast6000.com", "m r b e a s t"):
            self.assertEqual(matcher.check(text).terms, ["mr beast"], text)

    def testStrongPhrasesMatchAlone(self):
        for text, term in (
            ("Get FREE NITRO now", "free nitro"),
            ("10% rakeback", "rakeback"),
            ("Withdrawal successful!", "withdrawal success"),
        ):
            self.assertIn(term, matcher.check(text).terms)

    def testScamPageMatches(self):
        found = matcher.check("Claim your BONUS, then withdraw to your wallet").terms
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
            self.assertFalse(matcher.check(text).flagged, text)

    def testNewsAboutScamsIsIgnored(self):
        for text in (
            "Bitcoin and ethereum fall, USDT holds its peg, wallet makers unaffected",
            "Banks warn of fake crypto giveaway posts that promise a reward "
            "for a small deposit to a wallet",
        ):
            result = matcher.check(text)
            self.assertGreaterEqual(len(result.weak), matcher.weakThreshold)
            self.assertFalse(result.flagged, text)

    def testWeakTermsWithAnActionPhraseMatch(self):
        for text in (
            "Crypto airdrop: connect your wallet, get USDT",
            "Casino bonus: enter promo code, withdraw to your wallet",
        ):
            self.assertTrue(matcher.check(text).flagged, text)

    def testActionPhrasesAreOptional(self):
        self.assertTrue(TermMatcher([], ["bank"], 1).check("bank").flagged)
        self.assertFalse(TermMatcher([], ["bank"], 1, ["pay"]).check("bank").flagged)

    def testRepeatsOfOneWeakTermDoNotAddUp(self):
        result = matcher.check("bank bank bank bank")
        self.assertEqual(result.weak, ["bank"])
        self.assertFalse(result.flagged)

    def testTermsAreCleanedUp(self):
        self.assertEqual(
            TermMatcher([" Free  NITRO "], [], 1).check("free nitro").terms,
            ["free nitro"],
        )

    def testBadConfigIsRejected(self):
        for arguments in (
            ([""], [], 1),
            ("abc", [], 1),
            ([], [], 0),
            ([], [], "3"),
            ([], [], 1, "abc"),
        ):
            with self.assertRaises(ValueError):
                TermMatcher(*arguments)
