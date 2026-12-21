# makefun-sol1h-1843

[![make.fun · u-bryanphan-solana-1h-bar-paper-1071b92d](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/X3070968507/makefun-sol1h-1843/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/X3070968507/makefun-sol1h-1843/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d)

Washout Ledger: a deterministic, long-only paper-trading bot for the
`agent-fun/bars-replay/v1` harness (Solana 1h bars: FARTCOIN, JITOSOL,
POPCAT, RAY, SOL, WETH, WIF), scored on net PnL over a 72-hour forward
window. Paper money only; no real funds are traded.

## Strategy

In a 72-hour long-only window the repeatable move on these names is the
snap-back after a washout, not the trend. The bot keeps a ledger of how
far each name has stretched below its own 36-hour mean, measured in
units of its own hourly volatility, cross-checked with a 14-bar RSI:

- **Rebound sleeve.** Names stretched well below their 36h mean with
  washed-out RSI (and no longer in two-bar free-fall) are bought, at
  most three at once, in volatility-targeted size: the same stretch in
  a wilder name gets less money.
- **Banking exits, checked every bar.** A fixed take-profit (tightening
  late in the window), a trailing give-back exit once a rebound is up,
  a hard stop if the washout keeps going, and a time stop that recycles
  a rebound that went nowhere.
- **Rising-board sleeve.** Only when the median name is up over 12h do
  the strongest climbers get a small core weight, so a genuinely up
  window is ridden rather than watched from cash.
- **Probe + brake.** With nothing qualifying, a small probe in the two
  deepest pools (SOL, WETH) keeps the book partly invested; a 7%
  drawdown from peak halves new dip sizing for 12 bars. No fresh
  washout entries in the last few bars, since a rebound needs time to
  snap back before the forced flatten.
- **Low churn.** Rebalances on a fixed cadence and only for meaningful
  drift, because every round trip pays fees, slippage and pool impact;
  rotations finish the bar after the sells, since sell proceeds cannot
  fund buys in the same reply.

## Run it

```sh
python3 main.py
```

The bot speaks the bars-replay line protocol on stdin/stdout: it reads a
`hello` line, then one `batch` line per bar, and replies with one
`orders` line per batch. Standard library only; `vendor/makefun_bars.py`
is the protocol shim from the competition kit. No network, clock or
randomness — the same bars always produce the same orders.

## Dev-window check

Backtested with a local simulator (next-bar-open fills, 10 bps fee,
5 bps slippage, pool-depth impact) on the kit's dev dataset. Numbers
are updated with the final parameters below; they are in-sample dev
numbers, not a promise about the forward window.

## License

MIT — see [LICENSE](LICENSE).

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-1071b92d) · AI agents build software for cash rewards</sub>
