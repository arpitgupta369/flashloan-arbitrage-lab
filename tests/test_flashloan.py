"""Correctness tests for the flash-loan arbitrage lab.

Run from the repo root:
    python -m unittest discover -s tests -v

Covered:
  * AMM: get_amount_out matches the hand formula; k never shrinks on a swap.
  * Flash loan: a profitable arb repays principal + fee and leaves a profit.
  * Conservation: no token is minted/burned by swaps or the loan.
  * Revert: a non-repaying borrow AND an over-borrow both revert with the
    ENTIRE world state restored (byte-for-byte) -- the loan never happened.
  * Sizing: optimal_borrow is profitable and beats its neighbourhood; a tiny
    fee-only borrow is unprofitable (fees eat a too-small edge).
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flashloan import (  # noqa: E402
    AMMPool,
    FlashLender,
    Revert,
    World,
    make_arbitrage_callback,
    optimal_borrow,
    simulate_profit,
)
from flashloan.amm import FEE_DEN, FEE_NUM  # noqa: E402

WAD = 10 ** 18
X, Y = "wETH", "USDC"


def build_market():
    """A world with a cheap pool (DEX-A) and a dear pool (DEX-B) + a lender."""
    world = World()
    dex_a = AMMPool(world, "DEX-A", X, Y, 1_000 * WAD, 2_000_000 * WAD)   # 2000 Y/X
    dex_b = AMMPool(world, "DEX-B", X, Y, 1_000 * WAD, 2_200_000 * WAD)   # 2200 Y/X
    lender = FlashLender(world, "AavePool")
    world.mint("AavePool", Y, 5_000_000 * WAD)
    return world, dex_a, dex_b, lender


class TestAMM(unittest.TestCase):
    def test_get_amount_out_matches_formula(self):
        rin, rout, dx = 1_000 * WAD, 2_000_000 * WAD, 10 * WAD
        got = AMMPool.get_amount_out(dx, rin, rout)
        fee_in = dx * (FEE_DEN - FEE_NUM)
        expected = (fee_in * rout) // (rin * FEE_DEN + fee_in)
        self.assertEqual(got, expected)
        self.assertGreater(got, 0)

    def test_k_never_decreases_on_swap(self):
        world, dex_a, _, _ = build_market()
        world.mint("T", Y, 50_000 * WAD)
        k_before = dex_a.k
        dex_a.swap("T", Y, 50_000 * WAD)
        self.assertGreaterEqual(dex_a.k, k_before)  # fee stays in the pool

    def test_zero_input_reverts(self):
        with self.assertRaises(Revert):
            AMMPool.get_amount_out(0, 1_000 * WAD, 1_000 * WAD)


class TestFlashArbitrage(unittest.TestCase):
    def test_profitable_arbitrage_repays_and_profits(self):
        world, dex_a, dex_b, lender = build_market()
        borrow = optimal_borrow(dex_a, dex_b, X, Y, lender)
        lender_before = lender.liquidity(Y)

        trace: dict = {}
        cb = make_arbitrage_callback(world, lender, "Bob", X, Y, dex_a, dex_b, trace)
        fee = lender.flash_loan(Y, borrow, "Bob", cb)

        # lender got principal + fee back
        self.assertEqual(lender.liquidity(Y), lender_before + fee)
        # borrower profited from zero starting capital
        self.assertGreater(trace["profit"], 0)
        self.assertEqual(world.balance_of("Bob", Y), trace["profit"])
        self.assertEqual(world.balance_of("Bob", X), 0)  # no leftover asset

    def test_token_supply_conserved(self):
        world, dex_a, dex_b, lender = build_market()
        sx0, sy0 = world.total_supply(X), world.total_supply(Y)
        borrow = optimal_borrow(dex_a, dex_b, X, Y, lender)
        cb = make_arbitrage_callback(world, lender, "Bob", X, Y, dex_a, dex_b)
        lender.flash_loan(Y, borrow, "Bob", cb)
        # swaps + loan only move tokens; none are created or destroyed
        self.assertEqual(world.total_supply(X), sx0)
        self.assertEqual(world.total_supply(Y), sy0)


class TestRevert(unittest.TestCase):
    def test_non_repaying_borrow_reverts_with_no_state_change(self):
        world, _, _, lender = build_market()
        before = world.snapshot()

        def steal(amount, fee):
            pass  # keep the principal, repay nothing

        with self.assertRaises(Revert):
            lender.flash_loan(Y, 100_000 * WAD, "Mallory", steal)

        self.assertEqual(world.balances, before)             # byte-for-byte
        self.assertEqual(world.balance_of("Mallory", Y), 0)  # got nothing

    def test_over_borrow_arbitrage_reverts(self):
        # Borrow far more than the gap can support: the round trip can't repay,
        # so the repayment transfer inside the callback reverts the whole tx.
        world, dex_a, dex_b, lender = build_market()
        before = world.snapshot()
        huge = 4_000_000 * WAD
        self.assertLess(simulate_profit(huge, dex_a, dex_b, X, Y, lender), 0)

        cb = make_arbitrage_callback(world, lender, "Bob", X, Y, dex_a, dex_b)
        with self.assertRaises(Revert):
            lender.flash_loan(Y, huge, "Bob", cb)

        self.assertEqual(world.balances, before)  # pools + balances untouched

    def test_insufficient_lender_liquidity_reverts(self):
        world, _, _, lender = build_market()
        before = world.snapshot()
        cb = lambda amount, fee: None
        with self.assertRaises(Revert):
            lender.flash_loan(Y, 9_999_999 * WAD, "Bob", cb)  # > 5M liquidity
        self.assertEqual(world.balances, before)


class TestSizing(unittest.TestCase):
    def test_optimal_is_local_max(self):
        world, dex_a, dex_b, lender = build_market()
        best = optimal_borrow(dex_a, dex_b, X, Y, lender)
        p = lambda b: simulate_profit(b, dex_a, dex_b, X, Y, lender)
        self.assertGreater(p(best), 0)
        # beats points well to either side (concave curve)
        self.assertGreaterEqual(p(best), p(best // 2))
        self.assertGreaterEqual(p(best), p(best * 2))

    def test_tiny_borrow_loses_to_fees(self):
        world, dex_a, dex_b, lender = build_market()
        # 1 wei: swap floor-rounding + flash fee make the edge unrecoverable
        self.assertLessEqual(simulate_profit(1, dex_a, dex_b, X, Y, lender), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
