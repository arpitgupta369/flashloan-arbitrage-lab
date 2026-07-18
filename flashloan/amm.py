"""Constant-product AMM pool (x*y=k), Uniswap-v2 style, with a swap fee.

A pool is just an account that holds reserves of two tokens. Its price comes
purely from the ratio of those reserves; there is no order book. To swap
`amount_in` of one token for the other we hold the product `x * y` (roughly)
constant and solve for the output, after skimming a fee off the input:

    amount_in_with_fee = amount_in * (FEE_DEN - FEE_NUM)     # 0.30% -> *997
    amount_out = reserve_out * amount_in_with_fee
               / (reserve_in * FEE_DEN + amount_in_with_fee)

Because the *whole* input still enters the reserve while only the post-fee
part counts against the curve, `k` strictly grows on every trade -- that
surplus is the LPs' fee income. All math is integer (floor) division, exactly
like Solidity, and it always rounds *against* the trader so the pool cannot be
drained by rounding.
"""

from __future__ import annotations

from .world import Revert, World

FEE_NUM = 3        # numerator of the 0.30% swap fee
FEE_DEN = 1000     # => fee multiplier is (1000 - 3)/1000 = 0.997


class AMMPool:
    def __init__(
        self,
        world: World,
        pool_id: str,
        token_x: str,
        token_y: str,
        reserve_x: int,
        reserve_y: int,
    ) -> None:
        self.world = world
        self.pool_id = pool_id
        self.x = token_x
        self.y = token_y
        world.mint(pool_id, token_x, reserve_x)
        world.mint(pool_id, token_y, reserve_y)

    # --- views -------------------------------------------------------------
    def reserve(self, token: str) -> int:
        return self.world.balance_of(self.pool_id, token)

    @property
    def k(self) -> int:
        return self.reserve(self.x) * self.reserve(self.y)

    def spot_price_y_per_x(self) -> float:
        """Marginal price of X quoted in Y (ignores fee/slippage). Float, for display only."""
        return self.reserve(self.y) / self.reserve(self.x)

    @staticmethod
    def get_amount_out(amount_in: int, reserve_in: int, reserve_out: int) -> int:
        """Uniswap-v2 output formula, integer/floor -- rounds against the trader."""
        if amount_in <= 0:
            raise Revert("amount_in must be positive")
        if reserve_in <= 0 or reserve_out <= 0:
            raise Revert("pool has no liquidity")
        amount_in_with_fee = amount_in * (FEE_DEN - FEE_NUM)
        numerator = amount_in_with_fee * reserve_out
        denominator = reserve_in * FEE_DEN + amount_in_with_fee
        return numerator // denominator

    # --- state-changing ----------------------------------------------------
    def swap(self, trader: str, token_in: str, amount_in: int) -> int:
        """Swap `amount_in` of `token_in` from `trader`; return tokens out."""
        if token_in == self.x:
            token_out = self.y
        elif token_in == self.y:
            token_out = self.x
        else:
            raise Revert(f"{token_in} is not in this pool")

        reserve_in = self.reserve(token_in)
        reserve_out = self.reserve(token_out)
        amount_out = self.get_amount_out(amount_in, reserve_in, reserve_out)
        if amount_out <= 0:
            raise Revert("swap yields zero output")

        # pull the input in, push the output out (both must succeed atomically)
        self.world.transfer(trader, self.pool_id, token_in, amount_in)
        self.world.transfer(self.pool_id, trader, token_out, amount_out)
        return amount_out
