#!/usr/bin/env python3
"""BTC Ledger entry bot (harness btc-ledger/v1).

Reads one JSON candle line per asset per 15-minute step on stdin and answers
exactly one decision line per input line on stdout:

    {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}

Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit of the
asset, BTC-quoted. The account starts with 1 BTC = 10^12 pBTC. An order fills
at the next candle's open for that asset with a 0.3% fee; the final score is
the end equity (everything liquidated back to BTC) discounted by the worst
peak-to-trough drawdown of the equity curve, so this bot's job is to be long
the strong assets while trends last and to sit in BTC the rest of the time.

The bot keeps an exact integer mirror of the grading ledger (balances,
quantities, pending orders, fill prices) so every decision is made against
the true portfolio state. Fills are pre-applied provisionally at each step
rollover using the previous close and corrected to the real open when the
filled asset's own candle arrives, which keeps the mirror in sync with the
engine even for decisions made early inside a step. Everything is a pure
function of the input stream: no clock, no randomness, no network.
"""

import json
import sys
from collections import deque

ASSETS = ("ETH", "SOL", "RAY")
STEP_MS = 900_000          # 15 minutes between consecutive steps
PBTC = 10 ** 12            # pBTC per BTC; also the quantity scale
QTY = 10 ** 12
FEE_NUM, FEE_DEN = 9970, 10000   # fills keep 99.7% (0.3% fee)
START = PBTC               # starting balance: 1 BTC in pBTC

HOLD = {"action": "hold"}


def _value(quantity, price):
    """pBTC value of `quantity` units at `price` pBTC per whole unit."""
    return quantity * price // QTY


def _after_fee(amount):
    return amount * FEE_NUM // FEE_DEN


class Ledger:
    """Integer-exact mirror of the grading ledger.

    State transitions follow the engine: an order decided at step t fills at
    the asset's next candle (t + STEP_MS) at that candle's open; a buy's spend
    leaves the BTC balance at the fill, before that step's decisions; a sell's
    proceeds arrive at the fill. Because a step's fills are only revealed one
    asset at a time (each asset's open arrives with its own line), fills are
    first applied provisionally at the previous close when the step rolls
    over, then undone and re-applied at the real open when the filled asset's
    line arrives.
    """

    def __init__(self):
        self.btc = START
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}                 # asset -> latest close (pBTC)
        self.pending = {}                # asset -> order dict
        self.fills = 0                   # filled orders so far
        self.step_t = None               # t of the step being processed
        self.step_index = -1             # 0-based index of the current step

    # -- equity ---------------------------------------------------------
    def equity(self):
        e = self.btc
        for a in ASSETS:
            q = self.qty[a]
            if q > 0 and a in self.latest:
                e += _value(q, self.latest[a])
        return e

    def invested_fraction(self):
        e = self.equity()
        if e == 0:
            return 0.0
        held = 0
        for a in ASSETS:
            if self.qty[a] > 0 and a in self.latest:
                held += _value(self.qty[a], self.latest[a])
        return held / e

    # -- fill bookkeeping -------------------------------------------------
    def _apply_fill(self, asset, order, price):
        """Apply a fill at an explicit price; returns the applied quantity
        for buys (0 if the buy degenerates) or the sold quantity."""
        if order["side"] == "buy":
            self.btc -= order["amount"]
            q = _after_fee(order["amount"]) * QTY // price
            self.qty[asset] += q
            return q
        amount = min(order["amount"], self.qty[asset])
        self.qty[asset] -= amount
        self.btc += _after_fee(_value(amount, price))
        return amount

    def _undo_provisional(self, asset, order):
        prov = order.get("prov")
        if prov is None:
            return
        if order["side"] == "buy":
            self.btc += order["amount"]
            self.qty[asset] -= prov
        else:
            self.qty[asset] += prov
            self.btc -= _after_fee(_value(prov, order["prov_price"]))
        order["prov"] = None

    def _rollover(self, t):
        self.step_t = t
        self.step_index += 1
        for asset, order in list(self.pending.items()):
            fill_t = order["t"] + STEP_MS
            if fill_t == t:
                # Provisionally apply the fill at the previous close so that
                # decisions later in this step see post-fill balances.
                price = self.latest.get(asset)
                if price is None:
                    continue
                if order["side"] == "buy":
                    self.btc -= order["amount"]
                    prov = _after_fee(order["amount"]) * QTY // price
                    self.qty[asset] += prov
                else:
                    prov = min(order["amount"], self.qty[asset])
                    self.qty[asset] -= prov
                    self.btc += _after_fee(_value(prov, price))
                order["prov"] = prov
                order["prov_price"] = price
            elif fill_t < t:
                # The fill candle never arrived (cannot happen on the graded
                # feed, where every asset has a candle every step): the
                # engine rejected the order, so unwind any provisional fill.
                self._undo_provisional(asset, order)
                del self.pending[asset]

    def on_line(self, asset, t, open_price, close_price):
        if self.step_t is None or t != self.step_t:
            self._rollover(t)
        order = self.pending.get(asset)
        if order is not None and order["t"] + STEP_MS == t:
            # This asset's fill is revealed now: replace the provisional
            # application with the real fill at this candle's open.
            self._undo_provisional(asset, order)
            if order["side"] == "buy":
                q = _after_fee(order["amount"]) * QTY // open_price
                if q == 0:
                    pass  # zero-quantity rejection: the spend never leaves
                else:
                    self.btc -= order["amount"]
                    self.qty[asset] += q
                    self.fills += 1
            else:
                amount = min(order["amount"], self.qty[asset])
                if amount > 0:
                    self.qty[asset] -= amount
                    self.btc += _after_fee(_value(amount, open_price))
                    self.fills += 1
            del self.pending[asset]
        elif order is not None and order["t"] + STEP_MS < t:
            self._undo_provisional(asset, order)
            del self.pending[asset]
        self.latest[asset] = close_price

    # -- order placement (mirrors the engine's decision-time checks) -----
    def place_buy(self, asset, pct, t):
        """Record a buy order if the engine would accept it. The requested
        percentage is stepped down (never below the 20% protocol minimum)
        until the spend fits the available BTC with a 1% safety margin, so
        the mirror never books an order the engine would reject."""
        e = self.equity()
        waiting = sum(o["amount"] for o in self.pending.values()
                      if o["side"] == "buy")
        room = (self.btc - waiting) * 99 // 100
        p = pct
        while p >= 20:
            want = e * p // 100
            if 0 < want <= room:
                self.pending[asset] = {"side": "buy", "amount": want, "t": t,
                                       "prov": None}
                return {"action": "buy", "pct": p}
            p -= 1
        return HOLD

    def place_sell(self, asset, pct, t, close_price):
        """Record a sell order sized as the engine sizes it: pct percent of
        total holdings converted at the latest close, capped at the quantity
        actually held (net of any sell already waiting)."""
        e = self.equity()
        want = e * pct // 100
        q = want * QTY // close_price
        current = self.pending.get(asset)
        waiting = current["amount"] if current and current["side"] == "sell" else 0
        amount = min(q, self.qty[asset] - waiting)
        if amount <= 0:
            return HOLD
        self.pending[asset] = {"side": "sell", "amount": amount, "t": t,
                               "prov": None}
        return {"action": "sell", "pct": pct}


# ---------------------------------------------------------------------------
# Strategy: patient per-asset trend following on BTC-quoted closes.
#
# The score is final BTC discounted by the worst drawdown, so the bot only
# risks capital when a trend is actually under way:
#   * Entry: an asset's 8-hour momentum (32 closes) must exceed +1.2% while
#     its 24-hour momentum (96 closes) is not in a confirmed downtrend
#     (above -0.5%). Enter with 33% of total holdings per asset, so at most
#     ~99% is ever invested and each position starts small enough that a
#     false start costs little drawdown.
#   * Exit: sell the whole position as soon as the 8-hour momentum turns
#     negative. BTC is the safe asset; there is no reason to ride a loser.
#   * Eligibility: a prize requires at least one filled trade. If nothing
#     has filled by step 272 of 288 and the book is empty, buy 20% of the
#     then-strongest asset once; the end-of-window liquidation closes it.
#     On a dead-flat window this costs roughly the two 0.3% fees on 20%.
#
# All comparisons are cross-multiplied integer comparisons on the raw pBTC
# closes, so the decision stream is bit-for-bit deterministic.
# ---------------------------------------------------------------------------

FAST = 32                    # 8 hours of 15-minute closes
SLOW = 96                    # 24 hours of 15-minute closes
ENTRY_NUM, ENTRY_DEN = 1012, 1000    # fast momentum must exceed +1.2%
VETO_NUM, VETO_DEN = 995, 1000       # slow momentum must exceed -0.5%
ENTRY_PCT = 33
TOKEN_STEP = 272
TOKEN_PCT = 20
HISTORY = 128


class Bot:
    def __init__(self):
        self.ledger = Ledger()
        self.closes = {a: deque(maxlen=HISTORY) for a in ASSETS}
        self.token_done = False

    def _momentum_up(self, asset, lag, num, den):
        """True if closes[-1] / closes[-1-lag] > num/den, exactly."""
        h = self.closes[asset]
        if len(h) <= lag:
            return None
        return h[-1] * den > h[-1 - lag] * num

    def _strongest(self):
        """Asset with the highest fast momentum, by exact integer ratios."""
        best = None
        for a in ASSETS:
            h = self.closes[a]
            if len(h) <= FAST:
                continue
            if best is None:
                best = a
                continue
            bh = self.closes[best]
            if h[-1] * bh[-1 - FAST] > bh[-1] * h[-1 - FAST]:
                best = a
        return best

    def decide(self, asset, t, open_price, close_price):
        led = self.ledger
        led.on_line(asset, t, open_price, close_price)
        self.closes[asset].append(close_price)
        if asset in led.pending:
            return HOLD
        if led.qty[asset] > 0:
            # Exit as soon as the fast trend breaks.
            if self._momentum_up(asset, FAST, 1, 1) is False:
                return led.place_sell(asset, 100, t, close_price)
            return HOLD
        # Flat in this asset: look for a trend entry.
        fast_ok = self._momentum_up(asset, FAST, ENTRY_NUM, ENTRY_DEN)
        if fast_ok:
            slow_ok = self._momentum_up(asset, SLOW, VETO_NUM, VETO_DEN)
            if slow_ok:
                return led.place_buy(asset, ENTRY_PCT, t)
        # Eligibility token trade: one small late buy if nothing ever filled.
        if (not self.token_done and led.fills == 0 and not led.pending
                and led.step_index >= TOKEN_STEP
                and all(led.qty[a] == 0 for a in ASSETS)
                and self._strongest() == asset):
            self.token_done = True
            return led.place_buy(asset, TOKEN_PCT, t)
        return HOLD


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        if not line.strip():
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        try:
            candle = json.loads(line)
            asset = candle["asset"]
            if asset not in ASSETS:
                answer = HOLD
            else:
                open_price = candle["open"] if "open" in candle else candle["o"]
                close_price = candle["close"] if "close" in candle else candle["c"]
                answer = bot.decide(asset, int(candle["t"]),
                                    int(open_price), int(close_price))
        except Exception:
            answer = HOLD
        out.write(json.dumps(answer, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
