"""Flash-loan arbitrage across two pools that price the same asset differently.

Two mock pools trade X against Y but at different prices (a "price gap"). The
classic 2-pool arb, funded entirely by a flash loan so it needs zero capital:

    1. flash-borrow Y
    2. buy cheap X on the low-price pool   (Y -> X)
    3. sell that X on the high-price pool  (X -> Y)  -> more Y than we started
    4. repay principal + flash fee, keep the leftover Y as profit

Everything runs inside the flash-loan callback. If step 3 fails to produce
enough Y, the repayment transfer in step 4 reverts and the ENTIRE transaction
unwinds -- so a losing arb simply never executes (only gas is lost on-chain).

`simulate_profit` and `optimal_borrow` are pure, read-only helpers: they run
the exact same integer math *without* touching state, so a searcher can size
the trade before committing to it.
"""

from __future__ import annotations

from typing import Callable

from .amm import AMMPool
from .lender import FlashLender
from .world import World


def make_arbitrage_callback(
    world: World,
    lender: FlashLender,
    borrower: str,
    token_x: str,
    token_y: str,
    cheap_pool: AMMPool,
    expensive_pool: AMMPool,
    trace: dict | None = None,
) -> Callable[[int, int], None]:
    """Build the flash-loan callback that performs the arbitrage and repays."""

    def on_flash_loan(amount: int, fee: int) -> None:
        # borrower now holds `amount` of Y (the flash principal)
        x_bought = cheap_pool.swap(borrower, token_y, amount)      # (2) buy cheap X
        y_received = expensive_pool.swap(borrower, token_x, x_bought)  # (3) sell high
        # (4) repay principal + fee; this transfer REVERTS if we came up short
        world.transfer(borrower, lender.lender_id, token_y, amount + fee)
        if trace is not None:
            trace.update(
                borrowed=amount,
                fee=fee,
                x_bought=x_bought,
                y_received=y_received,
                repaid=amount + fee,
                profit=y_received - amount - fee,   # leftover Y kept by borrower
            )

    return on_flash_loan


def simulate_profit(
    borrow: int,
    cheap_pool: AMMPool,
    expensive_pool: AMMPool,
    token_x: str,
    token_y: str,
    lender: FlashLender,
) -> int:
    """Profit (in Y) of borrowing `borrow` Y and running the round trip, WITHOUT
    changing state. Uses the identical integer swap math. Can be negative."""
    if borrow <= 0:
        return 0
    x_bought = AMMPool.get_amount_out(
        borrow, cheap_pool.reserve(token_y), cheap_pool.reserve(token_x)
    )
    if x_bought <= 0:
        return 0
    y_received = AMMPool.get_amount_out(
        x_bought, expensive_pool.reserve(token_x), expensive_pool.reserve(token_y)
    )
    return y_received - borrow - lender.fee_for(borrow)


def optimal_borrow(
    cheap_pool: AMMPool,
    expensive_pool: AMMPool,
    token_x: str,
    token_y: str,
    lender: FlashLender,
) -> int:
    """Ternary-search the (concave) profit curve for the near-optimal borrow.

    Profit(B) rises then falls: small B under-uses the gap, large B moves both
    pools against you and the fees dominate. That single peak lets ternary
    search converge in ~130 steps; a short linear scan of the final window
    pins down the exact peak against integer-floor noise.
    """
    lo, hi = 1, min(cheap_pool.reserve(token_y), lender.liquidity(token_y))

    def profit(b: int) -> int:
        return simulate_profit(b, cheap_pool, expensive_pool, token_x, token_y, lender)

    for _ in range(256):
        if hi - lo <= 4:
            break
        m1 = lo + (hi - lo) // 3
        m2 = hi - (hi - lo) // 3
        if profit(m1) < profit(m2):
            lo = m1
        else:
            hi = m2

    best = max(range(lo, hi + 1), key=profit)
    return best
