"""A tiny 'chain state' with snapshot/restore to model EVM atomicity.

The whole reason a flash loan is even possible is that the EVM executes a
transaction *atomically*: if any `require()`/`assert` fails before the call
finishes, every state change made along the way is REVERTED, as if the
transaction never ran. A lender can therefore hand out unsecured capital and
simply demand, at the end of the same transaction, that principal + fee came
back -- if it didn't, the whole thing unwinds and the loan never happened.

We model that here with a `snapshot()` of all balances taken at the start of
the transaction and a `restore()` on failure. `Revert` is our `require()`.

Amounts are Python ints in the token's smallest unit (like wei), so there is
NO floating-point rounding anywhere in this lab.
"""

from __future__ import annotations

import copy
from collections import defaultdict


class Revert(Exception):
    """Aborts the current transaction. Mirrors an EVM `revert`/failed require()."""


def _new_token_map() -> defaultdict:
    return defaultdict(int)


class World:
    """Global ledger: balances[account][token] -> int (smallest units)."""

    def __init__(self) -> None:
        self.balances: defaultdict = defaultdict(_new_token_map)

    # --- balance helpers ---------------------------------------------------
    def mint(self, account: str, token: str, amount: int) -> None:
        """Create tokens out of thin air (test/setup only)."""
        if amount < 0:
            raise Revert("cannot mint a negative amount")
        self.balances[account][token] += amount

    def balance_of(self, account: str, token: str) -> int:
        return self.balances[account][token]

    def transfer(self, sender: str, recipient: str, token: str, amount: int) -> None:
        """Move `amount` of `token` from sender to recipient, or revert."""
        if amount < 0:
            raise Revert("cannot transfer a negative amount")
        if self.balances[sender][token] < amount:
            raise Revert(
                f"{sender} has insufficient {token}: "
                f"{self.balances[sender][token]} < {amount}"
            )
        self.balances[sender][token] -= amount
        self.balances[recipient][token] += amount

    def total_supply(self, token: str) -> int:
        """Sum of `token` across every account -- must be conserved by trades."""
        return sum(bal[token] for bal in self.balances.values())

    # --- transaction boundary ---------------------------------------------
    def snapshot(self) -> dict:
        """Deep copy the entire ledger (the pre-transaction state)."""
        return copy.deepcopy(self.balances)

    def restore(self, snap: dict) -> None:
        """Roll the ledger back to a snapshot -- an EVM-style revert."""
        self.balances = copy.deepcopy(snap)
