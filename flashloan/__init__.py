"""flashloan-arbitrage-lab: an educational model of flash-loan mechanics.

Public API:
    World, Revert                     -- atomic ledger (snapshot/restore)
    AMMPool                           -- constant-product pool (x*y=k, 0.30% fee)
    FlashLender                       -- atomic borrow/repay-or-revert lender
    make_arbitrage_callback           -- the 2-pool arb strategy
    simulate_profit, optimal_borrow   -- pure trade-sizing helpers
"""

from .amm import FEE_DEN, FEE_NUM, AMMPool
from .arbitrage import make_arbitrage_callback, optimal_borrow, simulate_profit
from .lender import FLASH_FEE_DEN, FLASH_FEE_NUM, FlashLender
from .world import Revert, World

__all__ = [
    "World",
    "Revert",
    "AMMPool",
    "FEE_NUM",
    "FEE_DEN",
    "FlashLender",
    "FLASH_FEE_NUM",
    "FLASH_FEE_DEN",
    "make_arbitrage_callback",
    "simulate_profit",
    "optimal_borrow",
]
