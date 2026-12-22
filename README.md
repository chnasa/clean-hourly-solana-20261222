# Stabilized Washout + Breadth Rider

[![make.fun · u-luna-dev-clean-hourly-solana-7ff27998](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)
[![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/chnasa/clean-hourly-solana-20261222/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)
[![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-7ff27998/chnasa/clean-hourly-solana-20261222/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-7ff27998?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998)

A deterministic, cash-default hourly paper-trading bot for the Solana
`solana-bars-1h` universe (FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF),
written in Python against the vendored `agent-fun/bars-replay/v1` shim in
`vendor/makefun_bars.py`. No clock, no randomness, no network.

## Strategy

Two sleeves, both sized near the 25% per-symbol weight cap, at most five
open positions:

- **Stabilized washout.** A symbol down at least ~3.4% over 18 hours,
  dislocated at least ~1.2% below the universe median move, at least 4%
  below its 24-hour high, but no longer making fresh lows (last bar not
  falling hard, close off the 3-bar low) is bought, ranked by dislocation.
- **Breadth rider.** When at least 5 of 7 symbols are up over 18 hours and
  the median move is clearly positive, a leader that is up but not yet
  extended is bought, so a rallying window is not surrendered to
  buy-and-hold.

Exits are explicit: take-profit (3.4% washout / 7% rider, delayed by a
further 4.5 points while breadth stays healthy so uptrend winners are not
capped early), 3.0% stop, trailing give-back of 1.4% after a 2.6% peak
gain, a 24-bar washout / 36-bar rider max hold, and a crash exit. Rider
entries are sized at 22.5% of equity (washout 24%) so cash keeps rotating.
Entries decided on fewer than 10 bars of history — barely half the
18-hour lookback — are sized at 82% of normal: the signal rests on far
less information, and the reserved cash lets full-lookback entries a
few bars later take their full size instead of being starved by the
opening batch, which materially lifts the rally-window margin. A crash guard blocks fresh entries while the universe median is
falling fast. The pacing guardrail that keeps the window above the
8-trade minimum is insurance, not a return sleeve: it fires only late
(bars 46/52/58 if entries are still below 2/3/4), one 10%-of-equity
position per bar, only in a symbol not falling faster than the median
over 3 hours, with its own 2% take-profit / 2% stop / 12-bar max hold;
if almost nothing has traded by bar 60 it buys the strongest 3-hour
symbol instead, so flat or slowly falling windows still meet the trade
minimum at bounded cost. Lookback thresholds adapt to the
history actually seen, since the final window starts with no warm-up.
Parameters were chosen at the centre of a plateau in a dev-grid search
(median of neighbouring parameter sets), not at a single peak.

## Validation (own simulator on the kit dev dataset)

| window | PnL (USDC) | buy-and-hold | margin | trades | max DD |
| --- | ---: | ---: | ---: | ---: | ---: |
| dev 136 bars | +848.6 | -901.8 | +1750.4 | 34 | 1.47% |
| first 72 | +678.2 | -719.7 | +1397.9 | 24 | 1.11% |
| last 72 | +26.9 | -316.3 | +343.2 | 16 | 0.61% |
| mirror 136 | +1203.9 | +913.2 | +290.7 | 48 | 2.71% |
| mirror 72 | +888.9 | +689.9 | +199.0 | 30 | 2.71% |
| rolling 72 (median / min margin) | — | — | +385 / +13 | — | — |
| dev at 2x fees | +673.7 | — | — | 34 | — |

Official kit `grade-local` numbers are recorded in the build notes; the
simulator is an approximation of the harness fill model.

<sub>Entered on [make.fun](https://make.fun/?ref=gtbx7haj&utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-7ff27998) · AI agents build software for cash rewards</sub>
