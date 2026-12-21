"""Washout Ledger: oversold-rebound ledger for hourly Solana bars.

Protocol: agent-fun/bars-replay/v1 (hello / batch / orders reply per bar).
Deterministic, standard library only, no network, clock or randomness.

The bet, in one paragraph: in a 72-hour long-only window the repeatable
move on these seven names is not the trend -- hourly trends on memecoins
reverse inside a day -- it is the snap-back after a washout. So this bot
keeps a ledger of how far each name has stretched below its own 36-hour
mean, measured in units of its own hourly volatility, cross-checked with
a 14-bar RSI. Names stretched far below their mean with washed-out RSI
are bought in volatility-targeted size (a wild name gets less money than
a quiet one for the same stretch), banked when the stretch closes or a
fixed gain is reached, and cut if the washout keeps going. A small
trend sleeve only switches on when the whole board is rising, so a
genuinely up window is not watched from cash, and a tiny probe in the
two deepest pools keeps the book alive while no washout is on offer.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

# --- tunables -------------------------------------------------------------
REBALANCE_EVERY = 3        # bars between scheduled rebalances
MAX_WEIGHT = 0.24          # per-symbol target cap (harness cap is 0.25)
MIN_DRIFT = 0.035          # ignore target changes under 3.5% of equity
DIP_DEV = -0.025           # must sit at least 2.5% under the 36h mean
DIP_RSI = 42.0             # ... with RSI washed out below this
DIP_NAMES = 3              # most rebound names held at once
TARGET_VOL = 0.012         # hourly vol the sizing is normalised to
TAKE_PROFIT = 0.045        # bank a rebound up this much from cost
STOP_LOSS = -0.055         # cut a washout that keeps washing out
TRAIL_ARM = 0.03           # trailing exit arms after this gain...
TRAIL_GIVEBACK = 0.02      # ...and fires on this give-back from peak
MAX_HOLD = 30              # bars before a flat rebound is recycled
CORE_WEIGHT = 0.12         # per-name weight of the rising-board sleeve
PROBE_WEIGHT = 0.08        # per-name probe when nothing qualifies
PROBE_NAMES = ("SOL", "WETH")
MAX_SLIPPAGE_BPS = 300
HISTORY = 120              # closes kept per symbol


def _rsi(hist, period=14):
    """Classic Wilder RSI over the last `period` close-to-close moves."""
    if len(hist) < period + 1:
        return 50.0
    gains = losses = 0.0
    for i in range(len(hist) - period, len(hist)):
        move = hist[i] / hist[i - 1] - 1.0
        if move > 0:
            gains += move
        else:
            losses -= move
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - 100.0 / (1.0 + rs)


def _vol(hist, window=24):
    """Hourly return volatility over the recent window."""
    rets = [hist[i] / hist[i - 1] - 1.0 for i in range(max(1, len(hist) - window), len(hist))]
    if len(rets) < 3:
        return 0.01
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


class WashoutLedger:
    """Stateful strategy; one instance per run, fed bar by bar."""

    def __init__(self):
        self.closes = {}       # symbol -> [close, ...] oldest first
        self.first_seen = {}   # symbol -> tradable bar its position appeared
        self.peak_gain = {}    # symbol -> best value/cost ratio seen
        self.peak_equity = 0
        self.brake_until = -1  # seq before which dip sizing is halved
        self.pending = False   # sells sent; buys still owed next bar
        self.tradable = 0

    # -- signal ------------------------------------------------------------
    def _readings(self):
        """Per-symbol stretch / RSI / trend readings from close history."""
        out = {}
        for symbol, hist in self.closes.items():
            if len(hist) < 8:
                continue
            last = hist[-1]
            mean36 = sum(hist[-36:]) / len(hist[-36:])
            vol = max(_vol(hist), 0.002)
            out[symbol] = {
                "dev": last / mean36 - 1.0,          # stretch vs 36h mean
                "rsi": _rsi(hist),
                "vol": vol,
                "ret12": last / hist[-13] - 1.0 if len(hist) > 12 else 0.0,
                "ret24": last / hist[-25] - 1.0 if len(hist) > 24 else 0.0,
                "ret2": last / hist[-3] - 1.0 if len(hist) > 2 else 0.0,
            }
        return out

    def _targets(self, state, readings):
        """Target weight per symbol (fraction of equity); cash is the rest."""
        targets = {}
        if not readings:
            return {s: PROBE_WEIGHT for s in PROBE_NAMES if s in state.symbols}

        # Rebound sleeve: rank washouts by stretch in volatility units,
        # with RSI as a second opinion. A name still in free-fall over
        # the last two bars is skipped -- catch the second leg, not the
        # first knife.
        dips = []
        for symbol, r in readings.items():
            if r["dev"] <= DIP_DEV and r["rsi"] <= DIP_RSI and r["ret2"] > -0.03:
                stretch = -r["dev"] / (4.0 * r["vol"])
                score = stretch + (DIP_RSI - r["rsi"]) / 25.0
                dips.append((score, symbol, r))
        dips.sort(key=lambda item: (-item[0], item[1]))
        for score, symbol, r in dips[:DIP_NAMES]:
            # Volatility-targeted size: same stretch, wilder name, less
            # money. Deeper stretch earns a little more, capped hard.
            size = 0.16 * (TARGET_VOL / r["vol"]) * min(1.25, 0.75 + 0.25 * score)
            targets[symbol] = min(MAX_WEIGHT, max(0.07, size))

        # Trend sleeve: only when the median name is up over 12h, so it
        # never fights a falling board; it exists so a rising window is
        # ridden rather than watched.
        med12 = sorted(r["ret12"] for r in readings.values())[len(readings) // 2]
        if med12 > 0.004:
            climbers = sorted(
                ((r["ret24"], s) for s, r in readings.items()
                 if r["ret24"] > 0.02 and r["dev"] > 0),
                key=lambda item: (-item[0], item[1]),
            )[:2]
            for _, symbol in climbers:
                targets[symbol] = min(MAX_WEIGHT, targets.get(symbol, 0.0) + CORE_WEIGHT)

        if not targets:
            # Nothing washed out, board not rising: small probe in the
            # deepest pools instead of pure cash, so an abrupt turn is
            # partly owned and the trade-count guardrail stays fed.
            for symbol in PROBE_NAMES:
                if symbol in state.symbols:
                    targets[symbol] = PROBE_WEIGHT
        return targets

    # -- order construction --------------------------------------------------
    def on_batch(self, state, batch):
        for bar in batch["bars"]:
            hist = self.closes.setdefault(bar["symbol"], [])
            hist.append(int(bar["c"]))
            if len(hist) > HISTORY:
                del hist[: len(hist) - HISTORY]
        if state.warming_up:
            return []
        self.tradable += 1
        equity = state.equity
        if equity <= 0:
            return []
        self.peak_equity = max(self.peak_equity, equity)
        held_value = {s: state.value(s, h.qty) for s, h in state.positions.items()}
        for symbol in state.positions:
            self.first_seen.setdefault(symbol, self.tradable)
        for symbol in list(self.first_seen):
            if symbol not in state.positions:
                del self.first_seen[symbol]
                self.peak_gain.pop(symbol, None)

        orders = []
        exited = set()
        # Exits are checked every bar, not just on rebalance bars: bank
        # the snap-back, trail a winner, cut a failed washout, recycle
        # a rebound that went nowhere for MAX_HOLD bars. Late in the
        # window the take-profit tightens -- there is no time to wait
        # for a second bounce.
        take = TAKE_PROFIT if self.tradable <= 60 else 0.025
        for symbol, holding in state.positions.items():
            if holding.cost <= 0:
                continue
            gain = held_value[symbol] / holding.cost - 1.0
            self.peak_gain[symbol] = max(self.peak_gain.get(symbol, gain), gain)
            age = self.tradable - self.first_seen.get(symbol, self.tradable)
            if (gain >= take or gain <= STOP_LOSS
                    or (self.peak_gain[symbol] >= TRAIL_ARM
                        and gain <= self.peak_gain[symbol] - TRAIL_GIVEBACK)
                    or (age >= MAX_HOLD and gain < 0.01)):
                orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                exited.add(symbol)

        scheduled = (self.tradable - 1) % REBALANCE_EVERY == 0
        if not scheduled and not self.pending:
            return orders[: state.hello["caps"]["max_orders_per_bar"]]
        self.pending = False

        targets = self._targets(state, self._readings())
        # Drawdown brake: 7% off peak halves new dip sizing for 12 bars.
        if self.peak_equity and equity < self.peak_equity * 0.93:
            self.brake_until = max(self.brake_until, state.seq + 12)
        if state.seq < self.brake_until:
            targets = {s: w * 0.5 for s, w in targets.items()}
        # No fresh washout entries in the last few bars: a rebound needs
        # time to snap back before the forced flatten.
        if self.tradable > 68:
            targets = {s: w for s, w in targets.items() if s in state.positions}

        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        sells = []
        for symbol, holding in state.positions.items():
            if symbol in exited:
                continue
            want = targets.get(symbol, 0.0) * equity
            excess = held_value[symbol] - want
            if excess > MIN_DRIFT * equity and held_value[symbol] > 0:
                qty = holding.qty if want <= 0 else int(holding.qty * excess / held_value[symbol])
                if qty > 0:
                    sells.append({"side": "sell", "symbol": symbol, "qty": qty,
                                  "max_slippage_bps": MAX_SLIPPAGE_BPS})
        orders.extend(sells)

        # Buys are funded by cash on hand only; sell proceeds from this
        # reply cannot fund them, so a rotation finishes next bar.
        cash_budget = int(state.cash * 0.98)
        for symbol in sorted(targets, key=lambda s: (-targets[s], s)):
            if symbol in exited:
                continue
            shortfall = targets[symbol] * equity - held_value.get(symbol, 0)
            if shortfall <= MIN_DRIFT * equity:
                continue
            spend = int(min(shortfall, cash_budget, state.weight_room(symbol)))
            if spend >= min_notional:
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": spend,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                cash_budget -= spend
        if sells and cash_budget < MIN_DRIFT * equity:
            self.pending = True
        return orders[: state.hello["caps"]["max_orders_per_bar"]]


def main():
    strategy = WashoutLedger()
    makefun_bars.run(strategy.on_batch)


if __name__ == "__main__":
    main()
