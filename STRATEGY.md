# Strategy — BTC Ledger entry

## What the score rewards

The final score is `floor(F × e_w / peak_w)`: the BTC balance after the
end-of-window liquidation, multiplied by one minus the worst drawdown of
the equity curve (marked to market at every step’s closes, starting from
1 BTC). Two consequences drive the whole design:

1. **Drawdown is forever.** A 5% dip early in the window caps the score at
   95% of whatever the final balance becomes, even if the bot later doubles
   its money. Capital preservation outranks aggression.
2. **Fees punish churn.** Every fill costs 0.3%. The kit’s momentum baseline
   trades 440 times on the practice window and finishes at 0.62 BTC despite
   trading the same assets that rose 7–10% — whipsaws plus fees destroy it.
   A good bot trades rarely and only when a trend is actually under way.

Sitting in BTC scores exactly 1.0 but is not prize-eligible (a prize
requires at least one filled trade), so the bot must trade — but as little
as the market allows.

## The rules the bot follows

All decisions are per-asset, computed from that asset’s BTC-quoted closes
only, with exact integer ratio comparisons (no floating point anywhere in
the signal path):

- **Entry.** Buy 33% of total holdings when the asset’s 8-hour momentum
  (close vs. the close 32 candles earlier) exceeds **+1.2%** *and* its
  24-hour momentum (96 candles) exceeds **−0.5%**. The slow-momentum veto
  keeps the bot from buying dead-cat bounces inside a confirmed downtrend;
  on synthetic downtrend variants of the practice window it is worth
  roughly +3 points of score.
- **Position sizing.** 33% per asset, independently — if all three assets
  qualify, ~99% is invested; if only one does, two-thirds of the account
  stays in BTC and drawdown from a false start is bounded near 1–2%.
  Bigger sizes (50–100%) scored worse on every practice sub-window: they
  amplify the early-window dip that permanently caps the score.
- **Exit.** Sell 100% of the position as soon as the 8-hour momentum stops
  being positive. No trailing stops, no partial trims (the protocol’s 20%
  minimum order size makes trims coarse anyway): BTC is the safe asset and
  a broken trend is exited, not negotiated with.
- **Eligibility token trade.** If no order has filled by step 272 of 288
  and the book is empty, buy 20% of the asset with the strongest 8-hour
  momentum, once. The end-of-window liquidation closes it. On a dead-flat
  window this costs ≈0.24% (fees plus a flat-momentum exit) and converts an
  ineligible 1.000000 into an eligible ≈0.9976.

## Execution fidelity

The bot carries an integer-exact mirror of the grading ledger — BTC
balance, per-asset quantities, pending orders — using the engine’s own
arithmetic (`value = qty × price / 10^12`, fills keep `× 9970 / 10000`).
Orders are placed only after replaying the engine’s decision-time checks
against the mirror, with the buy percentage stepped down under a 1% safety
margin so the bot never submits an order the engine would reject (0 rejected
orders on the practice window). Because a step’s fills are revealed one
asset at a time, fills are pre-applied provisionally at the previous close
when a step rolls over and corrected to the real open when the filled
asset’s candle arrives; sizing decisions therefore always see post-fill
balances.

## Determinism and limits

The decision stream is a pure function of the input candles: integer math
only, no wall clock, no randomness, no network, no files. Two runs over the
practice window produce byte-identical output (verified). A full 864-line
window processes in well under a second, far inside the 300 s limit, and
the bot answers `hold` and keeps going on any malformed line rather than
dying mid-stream.

## Practice evidence (kit window, kit TypeScript engine)

- This bot: score **1.046308 BTC**, final 1.067092, worst drawdown 1.95%,
  7 filled trades, 0 rejections.
- Kit momentum baseline: 0.620892 BTC (440 trades, 21.2% drawdown).
- Buy-and-hold single asset scores 1.026–1.069 on this particular window
  but carries the full asset drawdown (up to 4.7%) and no protection if the
  graded window trends down; on return-flipped and time-reversed variants
  of the practice window this bot scores 0.9796 / 0.9713 while staying
  eligible, which is the regime insurance the sizing and veto are buying.
