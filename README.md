[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/mhmdfirdaus263/btc-ledger-entry/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/mhmdfirdaus263/btc-ledger-entry/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# BTC Ledger — patient trend-following bot

Entry for the make.fun bounty **“BTC Ledger: Trade 3 Assets, Keep the Most
BTC”** (`btc-ledger/v1` harness). The bot trades ETH, SOL and RAY against BTC
over a replayed 3-day window of 15-minute candles (288 steps), starting from
1 BTC. Orders fill at the next candle’s open with a 0.3% fee, everything is
liquidated back to BTC at the end, and the score is the final BTC amount
discounted by the worst peak-to-trough drawdown of the equity curve — so the
game is to capture real trends while never giving much back.

`main.py` is a self-contained Python 3 program (standard library only). It
reads one JSON candle line per asset per step on stdin and answers exactly
one decision line per input line on stdout:

```json
{"action":"hold"}
{"action":"buy","pct":33}
{"action":"sell","pct":100}
```

Run it the way the grader does:

```sh
python3 -P -s main.py < candles.ndjson > decisions.ndjson
```

The bot is a pure function of the candle stream: no clock, no randomness, no
network, no state outside the process. Two runs over the same window produce
byte-identical decision streams.

## Strategy in brief

Per-asset trend following on BTC-quoted closes (full write-up in
[STRATEGY.md](STRATEGY.md)):

- **Entry** — buy 33% of total holdings in an asset whose 8-hour momentum
  (32 closes) exceeds **+1.2%**, provided its 24-hour momentum (96 closes) is
  above **−0.5%** (a veto against buying into a confirmed downtrend). Each
  asset is sized independently, so at most ~99% is ever invested.
- **Exit** — sell the whole position as soon as the 8-hour momentum stops
  being positive. BTC is the safe asset; losers are not ridden.
- **Eligibility** — a prize needs at least one filled trade, so if nothing
  has filled by step 272 of 288 and the book is empty, the bot buys 20% of
  the then-strongest asset once and lets the end-of-window liquidation close
  it.

Decisions are computed against an integer-exact mirror of the grading
ledger (balances, quantities, pending orders, fill prices), so position
sizing uses the true portfolio state; pending fills are pre-applied
provisionally at each step rollover and corrected to the real open when the
filled asset’s candle arrives.

## Practice-window results

On the kit’s practice window (2026-12-01 → 2026-12-04), verified against the
kit’s own TypeScript ledger engine:

| Bot | Score (BTC) | Final (BTC) | Worst drawdown | Trades |
| --- | --- | --- | --- | --- |
| This bot | **1.046308** | 1.067092 | 1.95% | 7 |
| Kit momentum baseline | 0.620892 | 0.787967 | 21.20% | 440 |
| Hold (not prize-eligible) | 1.000000 | 1.000000 | 0.00% | 0 |

Stress checks on synthetic variants of the same window: return-flipped
(downtrend) 0.9796 BTC, time-reversed 0.9713 BTC, dead-flat 0.9976 BTC (the
eligibility trade fires once, as designed).

## Files

- `main.py` — the bot (entrypoint).
- `STRATEGY.md` — strategy rationale and risk controls.
- `LICENSE` — MIT, © Muhammad Firdaus.
- `.makefun/owner.json` — make.fun ownership record for this entry.
