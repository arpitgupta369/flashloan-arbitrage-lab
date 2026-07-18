"""A flash-loan provider with atomic settlement.

Flash loan = borrow -> use -> repay, ALL inside one transaction. The lender:

    1. takes a snapshot of the world (the transaction boundary),
    2. transfers the principal to the borrower,
    3. calls the borrower's callback -- arbitrary logic that must repay,
    4. checks that principal + fee is back; if not, REVERTS everything.

Step 4 is the entire security model: the loan is unsecured, but it is safe
because a borrower who fails to repay causes the transaction (including the
transfer in step 2) to be undone. This mirrors Aave's `flashLoan` / EIP-3156.
"""

from __future__ import annotations

from typing import Callable

from .world import Revert, World

FLASH_FEE_NUM = 9        # 0.09% flash-loan fee (Aave v2 uses 0.09%)
FLASH_FEE_DEN = 10_000

# The callback receives (amount, fee) and must, before it returns, transfer
# amount + fee of `token` back to the lender.
FlashCallback = Callable[[int, int], None]


class FlashLender:
    def __init__(self, world: World, lender_id: str) -> None:
        self.world = world
        self.lender_id = lender_id

    def fee_for(self, amount: int) -> int:
        """Flash fee, rounded UP so the pool never loses to integer division."""
        return (amount * FLASH_FEE_NUM + FLASH_FEE_DEN - 1) // FLASH_FEE_DEN

    def liquidity(self, token: str) -> int:
        return self.world.balance_of(self.lender_id, token)

    def flash_loan(
        self,
        token: str,
        amount: int,
        borrower: str,
        on_flash_loan: FlashCallback,
    ) -> int:
        """Lend `amount` of `token` to `borrower` for the duration of the
        callback. Returns the fee paid on success; raises `Revert` (and undoes
        every state change) if the borrower fails to repay principal + fee."""
        world = self.world
        if amount <= 0:
            raise Revert("flash loan amount must be positive")
        if self.liquidity(token) < amount:
            raise Revert("lender liquidity too low")

        fee = self.fee_for(amount)
        owed_after = self.liquidity(token) + fee     # target lender balance
        snap = world.snapshot()                      # <-- transaction boundary

        try:
            # (2) hand principal to borrower
            world.transfer(self.lender_id, borrower, token, amount)
            # (3) borrower does whatever it wants and MUST repay inside this call
            on_flash_loan(amount, fee)
            # (4) settlement: did the lender get principal + fee back?
            if self.liquidity(token) < owed_after:
                raise Revert(
                    f"flash loan not repaid: lender has {self.liquidity(token)}, "
                    f"needs {owed_after}"
                )
        except Revert:
            world.restore(snap)                      # <-- EVM-style revert
            raise
        return fee
