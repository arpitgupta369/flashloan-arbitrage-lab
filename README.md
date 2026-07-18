# Flash-Loan Arbitrage Lab

**Borrow millions with zero collateral, arbitrage a price gap between two AMM pools, and repay in the same transaction -- or the whole thing reverts as if it never happened.**

## What this is

A **flash loan** is a DeFi primitive that only works because an EVM transaction is *atomic*: you can borrow an uncollateralised amount, do anything you like with it, and as long as you return principal + fee before the transaction ends, the lender is safe -- if you don't, the transaction REVERTS and every state change (including the loan itself) is undone. This repo reimplements that mechanic from scratch in pure Python, then uses it for the canonical application: **arbitrage**. Two mock constant-product pools price the same asset differently, and a searcher with no capital of their own flash-borrows, buys cheap on one pool, sells dear on the other, repays the loan, and keeps the spread. It is a teaching reference for how borrow-use-repay atomicity works -- not a trading bot.

## How it works

Three pieces, all using integer (wei-scale) math -- no floats anywhere:

- **Atomic ledger (`world.py`).** The world is a `balances[account][token] -> int` map. Before a flash loan runs it takes a deep-copy `snapshot()`; a failed check raises `Revert` and calls `restore()`, rolling every balance back. This is our model of an EVM transaction: all-or-nothing.
- **Constant-product AMM (`amm.py`).** Each pool is an account holding reserves of two tokens with price set by their ratio (`reserve_y / reserve_x`). A swap skims a 0.30% fee off the input, then holds `x * y = k` to solve for the output -- the Uniswap-v2 formula, integer-floored so it always rounds *against* the trader:

  ```
  amount_in_with_fee = amount_in * (1000 - 3)          # 0.30% fee
  amount_out = reserve_out * amount_in_with_fee
             / (reserve_in * 1000 + amount_in_with_fee)
  ```

  The full input still enters the reserve while only the post-fee part counts against the curve, so `k` strictly grows on every trade (that surplus is LP fee income).
- **Flash lender (`lender.py`).** `flash_loan(token, amount, borrower, callback)` snapshots the world, transfers the principal to the borrower, invokes the borrower's callback, then checks the lender's balance is back to `principal + fee`. If not -> `Revert` -> `restore()`. The fee is 0.09% (Aave-style), rounded up so rounding never favours the borrower. This is the shape of Aave's `flashLoan` / EIP-3156's `onFlashLoan`.

**The arbitrage (`arbitrage.py`)** runs entirely inside the callback: (1) flash-borrow Y, (2) swap Y->X on the cheap pool, (3) swap X->Y on the dear pool, (4) transfer principal + fee back to the lender; leftover Y is profit. Because the profit curve `P(B)` rises then falls (too small under-uses the gap; too large moves both pools against you and the fee dominates), it is concave with a single peak, so `optimal_borrow` **ternary-searches** it in ~130 read-only steps to size the loan before committing. If step 3 can't produce enough to repay in step 4, the repayment transfer reverts and the trade simply never executes.

## Features

- `World` ledger with `snapshot()` / `restore()` and a `Revert` exception -- a faithful model of EVM transaction atomicity, in integer units only.
- `AMMPool`: constant-product (`x*y=k`) pricing with a 0.30% fee, `get_amount_out` matching Uniswap-v2 exactly, and `k` provably non-decreasing per swap.
- `FlashLender`: unsecured `flash_loan` that pays out, runs a callback, and enforces `principal + fee` repayment atomically -- reverting the entire world on failure.
- The classic **2-pool arbitrage** funded 100% by the flash loan (zero starting capital), with a trace of every leg.
- `optimal_borrow`: ternary search over the concave profit curve (pure, read-only) to size the trade; `simulate_profit` for what-if sizing without touching state.
- Two failure demos that both revert cleanly: a borrower who never repays, and an over-borrow whose round trip can't cover the debt.
- Token-supply conservation asserted across swaps + loans; `--demo` walkthrough and a 10-test `unittest` suite.
- Zero third-party dependencies -- Python standard library only.

## Tech stack

- **Python 3.8+** (developed on 3.13)
- `copy` (deep snapshot for revert), `collections.defaultdict` (the ledger), `argparse` (demo CLI)
- `unittest` for the test suite
- No external packages, no `pip install`. No `random` is used -- there is no key or nonce material in this lab, only deterministic integer reserve math.

## Installation

```bash
git clone https://github.com/arpitgupta369/flashloan-arbitrage-lab.git
cd flashloan-arbitrage-lab
python --version   # 3.8 or newer; no pip install needed
```

## Usage

Run the full walkthrough:

```bash
python demo.py --demo
```

Expected output:

```
================================================================
 FLASH-LOAN ARBITRAGE LAB  (borrow -> arb -> repay, atomically)
================================================================

[1] Market state -- same asset, two prices (an arbitrage window)
    DEX-A  1,000.00 wETH / 2,000,000.00 USDC  -> 2,000.00 USDC/wETH  (cheap)
    DEX-B  1,000.00 wETH / 2,200,000.00 USDC  -> 2,200.00 USDC/wETH  (dear)
    price gap: wETH is 10.00% dearer on DEX-B
    lender liquidity: 5,000,000.00 USDC
    arbitrageur 'Bob' own capital: 0.00 USDC  (yes, zero)

[2] Size the loan: ternary-search the profit curve (no state change)
    near-optimal borrow = 45,396.27 USDC

[3] Execute flash-loan arbitrage (all inside ONE transaction)
    borrowed        : 45,396.27 USDC
    bought on DEX-A : 22.129255 wETH
    sold on DEX-B   : 47,490.53 USDC
    flash fee 0.09% : 40.86 USDC
    repaid to lender: 45,437.13 USDC
    PROFIT kept     : 2,053.40 USDC  (from zero capital)

    checks:
      lender made whole (+fee)? True  (5,000,000.00 -> 5,000,040.86 USDC)
      Bob's balance == profit?  True
      wETH supply conserved?     True
      USDC supply conserved?     True

[4] Failing tx: a borrower takes the money and never repays
    -> REVERT: flash loan not repaid: lender has 4954644586786871136275397, needs 5000081713285740798673512
    world state after revert == before? True
    Mallory kept: 0.00 USDC  (nothing -- the loan never happened)

================================================================
 DONE: profitable arb repaid loan+fee; non-repaying tx left no trace
================================================================
```

The output is fully deterministic -- it's all integer reserve math, so these numbers reproduce on every run.

Run the test suite:

```bash
python -m unittest discover -s tests -v
```

## Project structure

```
flashloan-arbitrage-lab/
├── flashloan/
│   ├── __init__.py        # package exports
│   ├── world.py           # World ledger + snapshot/restore + Revert (atomicity)
│   ├── amm.py             # AMMPool: constant-product x*y=k with a 0.30% fee
│   ├── lender.py          # FlashLender: atomic borrow/repay-or-revert
│   └── arbitrage.py       # 2-pool arb callback + optimal_borrow (ternary search)
├── tests/
│   └── test_flashloan.py  # 10 unittest checks (arb, revert, conservation, sizing)
├── demo.py                # `python demo.py --demo`
├── README.md
├── LICENSE
├── requirements.txt       # (none -- standard library only)
└── .gitignore
```

## Security / Educational disclaimer

**This is an educational / reference implementation. It is NOT audited, NOT constant-time, and NOT suitable for production or for handling real funds.** The atomic-revert and arbitrage models are deliberately simplified:

- **Simulated atomicity, not the EVM.** Transaction "revert" is modelled with a Python deep-copy snapshot/restore, not gas metering, opcode semantics, `try/catch` at the call level, or nested-call revert propagation. There is no mempool, no block, no reentrancy surface, and no real settlement guarantee.
- **Toy market.** Two single-hop pools, a single fee tier, no routing, no slippage guard on the arb legs, and prices that are instantaneously manipulable. Real arbitrage competes in a public mempool where **MEV** (sandwiching, priority-gas auctions, backrunning by other searchers) means the edge shown here rarely survives to you.
- **`optimal_borrow` is near-optimal**, not provably exact: ternary search on the integer-floored profit curve plus a short linear scan of the final window. Good enough to size a demo trade; not a solver.
- **No token standard.** Balances are a plain int map -- no ERC-20 `approve`/`transferFrom` allowance model, no fee-on-transfer or rebasing tokens, no decimals other than the fixed `WAD` scale used for display.
- Flash loans are a legitimate tool (arbitrage, collateral swaps, liquidations) but are also the funding mechanism behind many real DeFi exploits (price-oracle manipulation, governance attacks). Study this **for education and authorized research ONLY** -- never point derivative code at a live protocol you are not authorized to test.

Use it to understand *why* borrow-use-repay atomicity is safe and how a price gap becomes profit -- not to run a bot.

---

Built by **Arpit Gupta** - [GitHub](https://github.com/arpitgupta369) . [LinkedIn](https://linkedin.com/in/arpit-gupta-060b302a7/)
