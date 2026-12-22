import unittest

import bot


class SignalTests(unittest.TestCase):
    def test_uptrend_gives_positive_capped_target(self):
        closes = [100.0 * (1.001 ** i) for i in range(240)]
        frac, info = bot.symbol_target_frac(closes, 0.07)
        self.assertGreater(frac, 0.0)
        self.assertLessEqual(frac, 0.07 * 1.15)

    def test_downtrend_gives_zero_without_bounce(self):
        closes = [100.0 * (0.999 ** i) for i in range(240)]
        frac, _ = bot.symbol_target_frac(closes, 0.07)
        self.assertEqual(frac, 0.0)

    def test_flat_market_gives_zero(self):
        frac, _ = bot.symbol_target_frac([100.0] * 240, 0.07)
        self.assertEqual(frac, 0.0)


class RiskLockTests(unittest.TestCase):
    def book(self, start=100_000.0, peak=100_000.0):
        return {"start_equity": start, "peak_equity": peak, "loss_locked": False}

    def test_profit_lock(self):
        scale, ret = bot.risk_scale(self.book(peak=100_250.0), 100_250.0)
        self.assertEqual(scale, 0.15)
        self.assertAlmostEqual(ret, 0.0025)

    def test_partial_profit_lock(self):
        scale, _ = bot.risk_scale(self.book(peak=100_150.0), 100_150.0)
        self.assertEqual(scale, 0.40)

    def test_loss_lock_sticks(self):
        book = self.book()
        scale, _ = bot.risk_scale(book, 99_800.0)
        self.assertEqual(scale, 0.0)
        scale, _ = bot.risk_scale(book, 100_100.0)
        self.assertEqual(scale, 0.0)

    def test_peak_giveback_lock(self):
        scale, _ = bot.risk_scale(self.book(peak=100_300.0), 100_100.0)
        self.assertEqual(scale, 0.25)

    def test_normal_scale(self):
        scale, _ = bot.risk_scale(self.book(peak=100_050.0), 100_050.0)
        self.assertEqual(scale, 1.0)


if __name__ == "__main__":
    unittest.main()
