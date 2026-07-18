"""Walkthrough of flash-loan mechanics + a 2-pool arbitrage.

    python demo.py --demo

Deterministic: every number is integer reserve math, so the output reproduces
exactly on every run. ASCII-only for Windows consoles.
"""

from __future__ import annotations

import argparse

from flashloan import (
    AMMPool,
    FlashLender,
    Revert,
    World,
    make_arbitrage_callback,
    optimal_borrow,
)

BAR = "=" * 64
WAD = 10 ** 18          # 1 token = 10**18 smallest units (like wei)

X = "wETH"              # the volatile asset we arbitrage
Y = "USDC"             # the numeraire we flash-borrow


def amt(units: int, dp: int = 2) -> str:
    """Render smallest-unit ints as a human token amount with thousands commas."""
    return f"{units / WAD:,.{dp}f}"


def run_demo() -> None:
    print(BAR)
    print(" FLASH-LOAN ARBITRAGE LAB  (borrow -> arb -> repay, atomically)")
    print(BAR)

    # ---- setup: two pools with a price gap + a flash lender ---------------
    world = World()
    # DEX-A prices wETH cheap: 2,000,000 USDC / 1000 wETH = 2000 USDC/wETH
    dex_a = AMMPool(world, "DEX-A", X, Y, 1_000 * WAD, 2_000_000 * WAD)
    # DEX-B prices wETH dear:  2,200,000 USDC / 1000 wETH = 2200 USDC/wETH
    dex_b = AMMPool(world, "DEX-B", X, Y, 1_000 * WAD, 2_200_000 * WAD)

    lender = FlashLender(world, "AavePool")
    world.mint("AavePool", Y, 5_000_000 * WAD)      # deep USDC liquidity

    pa, pb = dex_a.spot_price_y_per_x(), dex_b.spot_price_y_per_x()
    print("\n[1] Market state -- same asset, two prices (an arbitrage window)")
    print(f"    DEX-A  {amt(dex_a.reserve(X))} {X} / {amt(dex_a.reserve(Y))} {Y}"
          f"  -> {pa:,.2f} {Y}/{X}  (cheap)")
    print(f"    DEX-B  {amt(dex_b.reserve(X))} {X} / {amt(dex_b.reserve(Y))} {Y}"
          f"  -> {pb:,.2f} {Y}/{X}  (dear)")
    print(f"    price gap: {X} is {(pb / pa - 1) * 100:.2f}% dearer on DEX-B")
    print(f"    lender liquidity: {amt(lender.liquidity(Y))} {Y}")
    print(f"    arbitrageur 'Bob' own capital: {amt(world.balance_of('Bob', Y))} {Y}"
          "  (yes, zero)")

    # ---- size the trade (pure, read-only search) --------------------------
    borrow = optimal_borrow(dex_a, dex_b, X, Y, lender)
    print("\n[2] Size the loan: ternary-search the profit curve (no state change)")
    print(f"    near-optimal borrow = {amt(borrow)} {Y}")

    # ---- the successful, atomic arbitrage ---------------------------------
    supply_x0, supply_y0 = world.total_supply(X), world.total_supply(Y)
    lender_y0 = lender.liquidity(Y)
    trace: dict = {}
    cb = make_arbitrage_callback(world, lender, "Bob", X, Y, dex_a, dex_b, trace)

    print("\n[3] Execute flash-loan arbitrage (all inside ONE transaction)")
    fee = lender.flash_loan(Y, borrow, "Bob", cb)
    print(f"    borrowed        : {amt(trace['borrowed'])} {Y}")
    print(f"    bought on DEX-A : {amt(trace['x_bought'], 6)} {X}")
    print(f"    sold on DEX-B   : {amt(trace['y_received'])} {Y}")
    print(f"    flash fee 0.09% : {amt(fee)} {Y}")
    print(f"    repaid to lender: {amt(trace['repaid'])} {Y}")
    print(f"    PROFIT kept     : {amt(trace['profit'])} {Y}  (from zero capital)")

    # ---- invariants that must hold ----------------------------------------
    print("\n    checks:")
    print(f"      lender made whole (+fee)? {lender.liquidity(Y) == lender_y0 + fee}"
          f"  ({amt(lender_y0)} -> {amt(lender.liquidity(Y))} {Y})")
    print(f"      Bob's balance == profit?  "
          f"{world.balance_of('Bob', Y) == trace['profit']}")
    print(f"      {X} supply conserved?     {world.total_supply(X) == supply_x0}")
    print(f"      {Y} supply conserved?     {world.total_supply(Y) == supply_y0}")

    # ---- the failing case: borrow but DON'T repay -> full revert -----------
    print("\n[4] Failing tx: a borrower takes the money and never repays")
    before = world.snapshot()

    def steal(amount: int, fee: int) -> None:
        # Mallory just keeps the principal -- no swaps, no repayment.
        pass

    try:
        lender.flash_loan(Y, borrow, "Mallory", steal)
        print("    -> loan settled (UNEXPECTED)")
    except Revert as exc:
        print(f"    -> REVERT: {exc}")

    unchanged = world.balances == before
    print(f"    world state after revert == before? {unchanged}")
    print(f"    Mallory kept: {amt(world.balance_of('Mallory', Y))} {Y}"
          "  (nothing -- the loan never happened)")

    print("\n" + BAR)
    print(" DONE: profitable arb repaid loan+fee; non-repaying tx left no trace")
    print(BAR)


def main() -> None:
    parser = argparse.ArgumentParser(description="Flash-loan arbitrage lab demo")
    parser.add_argument("--demo", action="store_true",
                        help="run the full borrow/arb/repay + revert walkthrough")
    args = parser.parse_args()
    if args.demo:
        run_demo()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
