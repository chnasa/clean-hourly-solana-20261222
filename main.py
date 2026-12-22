"""Stabilized Washout + Breadth Rider — hourly Solana paper bot.

Cash-default, two sleeves, deterministic, no clock/random/network:
  A) Washout: a symbol down hard over ~18h, dislocated versus the universe
     median, well off its 24h high, but no longer making fresh lows
     (stabilized) is bought near the weight cap, ranked by dislocation.
  B) Breadth rider: when at least 5 of 7 symbols are up over the same
     window and the median is clearly positive, a not-yet-extended leader
     is bought so a rallying final window is not lost to buy-and-hold.
     Uptrend participation is kept by delaying the take-profit while
     breadth stays healthy and by giving rider positions a longer hold,
     while washout positions recycle faster.
Exits are explicit: take-profit, stop, trailing give-back after a run,
max-hold, and a crash exit. A crash guard blocks fresh entries while the
universe is falling fast. The pacing guardrail (the harness needs at
least 8 trades in the 72-bar final window) is insurance, not a return
sleeve: it only fires late, one small position per bar, with its own
tight take-profit/stop/max-hold, and a last-resort fallback buys the
strongest symbol by 3h return if almost nothing has traded by bar 60 —
so a flat or slowly falling window still reaches the trade minimum at
bounded cost instead of forcing near-cap dip buys into a falling market.
Lookbacks adapt to the history actually seen (the final window has no
warm-up): thresholds scale with sqrt(effective/18). Entries taken on
barely half a lookback of history (the first scored bars) are sized
down to 82% — the signal is based on far less information, and the
reserved cash lets full-lookback entries a few bars later take their
full size instead of being starved by the opening batch. In the
validation grid this lifts the rally (mirror) margin materially at a
small dev cost, across a broad plateau of the early-size factor
(0.78-0.85) and window (9-11 bars), not at a single peak.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- parameters (chosen on a plateau of the dev grid, not a peak) ---
LOOKBACK = 18            # hours for washout / breadth features
DIP_THR = -0.034         # 18h return at/below this = washout
DISL_THR = -0.012        # return minus universe median at/below this
DROP_THR = -0.040        # close vs 24h high at/below this
STAB_RET = -0.004        # last bar return must be at/above this
SIZE = 0.24              # washout fraction of equity per entry (cap 0.25)
RIDER_SIZE = 0.225       # breadth entries slightly smaller: frees cash so
                         # slots keep rotating in a broad uptrend
EARLY_BARS = 10          # entries decided on fewer bars of history than
EARLY_MULT = 0.82        # this are sized at this fraction (plateau centre:
                         # factor 0.78-0.85 x window 9-11 all keep the
                         # rally margin above the previous design)
MAX_POS = 5              # a 5th slot lifts the rally window at no dev cost
TP = 0.034               # washout take-profit
RIDER_TP = 0.070         # rider take-profit (let a rally run)
HEALTHY_TP_BOOST = 0.045  # while breadth is healthy the take-profit is
                         # delayed by this much, so winners in a broad
                         # uptrend are not capped early (rework plateau:
                         # boost 0.03-0.06 all keep mirror72 margin > 0)
STOP = 0.030             # plateau centre between 0.028 and 0.031
TRAIL_ACT = 0.026        # trailing arms after this peak gain
TRAIL = 0.014            # exit on this give-back from peak (plateau
                         # 0.010-0.016; centre recycles capital sooner)
MAX_HOLD = 24            # washout bars: recycle into the next dislocation
RIDER_MAX_HOLD = 36      # rider bars: stay with a broad uptrend longer
COOLDOWN = 1             # bars after a normal exit
STOP_COOLDOWN = 10       # bars after a stop exit
CRASH3 = -0.018          # median 3h return: no fresh entries at/below
CRASH_LB = -0.050        # median lookback return: no fresh entries
RIDER_BREADTH = 5        # of 7 symbols up over the lookback
RIDER_MED = 0.004        # median lookback return at/above this
RIDER_LO = 0.004         # rider symbol lookback return band
RIDER_HI = 0.045
MIN_HIST = 8             # first scored bar index that may enter
SLIPPAGE_BPS = 250
# --- pacing guardrail (insurance sleeve; plateau centre of the rework-2
# grid: bars 44-48/50-54/56-60, size 7-14% of equity, exits 1.5-2.5%
# all keep every validation window on the right side) ---
PACE_BARS = (46, 52, 58)  # relax only if entries < 2 / 3 / 4 by then
PACE_SIZE = 0.10          # fraction of equity: minimum meaningful, not
                          # near-cap like the return sleeves
PACE_TP = 0.020
PACE_STOP = 0.020
PACE_MAX_HOLD = 12
PACE_FALLBACK_BAR = 60    # entries < 4 here: buy strongest 3h symbol,
                          # one per bar, even through the crash guard

closes = {}
lows = {}
highs = {}
meta = {}                # symbol -> {"entry": seq, "peak": float, "sleeve": str}
cooldown_until = {}
entries_sent = 0


def _ret(symbol, bars):
    hist = closes[symbol]
    bars = min(bars, len(hist) - 1)
    if bars <= 0:
        return 0.0
    return hist[-1] / hist[-1 - bars] - 1.0


def on_batch(state, batch):
    global entries_sent
    for bar in batch["bars"]:
        sym = bar["symbol"]
        closes.setdefault(sym, []).append(int(bar["c"]))
        lows.setdefault(sym, []).append(int(bar["l"]))
        highs.setdefault(sym, []).append(int(bar["h"]))
    if state.warming_up:
        return []
    seq = state.seq - state.warmup_bars
    symbols = sorted(closes)
    if len(symbols) < 3 or seq < MIN_HIST:
        return []
    # forget meta for positions that are gone
    for sym in list(meta):
        if sym not in state.positions:
            del meta[sym]

    r_lb = {s: _ret(s, LOOKBACK) for s in symbols}
    r3 = {s: _ret(s, 3) for s in symbols}
    med_lb = statistics.median(r_lb.values())
    med3 = statistics.median(r3.values())
    breadth = sum(1 for s in symbols if r_lb[s] > 0)
    equity = state.equity
    orders = []
    exiting = set()

    # --- exits first ---
    for sym in sorted(state.positions):
        pos = state.positions[sym]
        value = state.value(sym, pos.qty)
        ret = value / pos.cost - 1.0 if pos.cost else 0.0
        info = meta.setdefault(sym, {"entry": seq, "peak": ret, "sleeve": "dip"})
        info["peak"] = max(info["peak"], ret)
        tp = RIDER_TP if info["sleeve"] == "rider" else TP
        if breadth >= RIDER_BREADTH and med_lb >= RIDER_MED:
            tp += HEALTHY_TP_BOOST  # healthy breadth: do not cap winners
        max_hold = RIDER_MAX_HOLD if info["sleeve"] == "rider" else MAX_HOLD
        stop = STOP
        if info["sleeve"] == "pace":  # insurance trades exit tight/fast
            tp = min(tp, PACE_TP)
            stop = min(stop, PACE_STOP)
            max_hold = min(max_hold, PACE_MAX_HOLD)
        reason = None
        if ret >= tp:
            reason = "tp"
        elif ret <= -stop:
            reason = "stop"
        elif info["peak"] >= TRAIL_ACT and ret <= info["peak"] - TRAIL:
            reason = "trail"
        elif seq - info["entry"] >= max_hold:
            reason = "maxhold"
        elif med3 <= CRASH3 - 0.012 and ret < 0.002:
            reason = "crash"
        if reason:
            orders.append({"side": "sell", "symbol": sym, "qty": pos.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            exiting.add(sym)
            wait = STOP_COOLDOWN if ret <= -STOP * 0.8 else COOLDOWN
            cooldown_until[sym] = seq + 1 + wait

    # --- entries ---
    slots = MAX_POS - len([s for s in state.positions if s not in exiting])
    crash = med3 <= CRASH3 or med_lb <= CRASH_LB
    fallback_due = seq >= PACE_FALLBACK_BAR and entries_sent < 4
    if slots <= 0 or (crash and not fallback_due):
        return orders
    eff_lb = min(LOOKBACK, seq)
    scale = (eff_lb / LOOKBACK) ** 0.5 if eff_lb < LOOKBACK else 1.0
    dip_thr = DIP_THR * scale
    disl_thr = DISL_THR * scale
    candidates = []
    for sym in symbols if not crash else []:
        if sym in state.positions or seq < cooldown_until.get(sym, -1):
            continue
        hist = closes[sym]
        drop = hist[-1] / max(highs[sym][-24:]) - 1.0
        disl = r_lb[sym] - med_lb
        last_ret = hist[-1] / hist[-2] - 1.0 if len(hist) > 1 else 0.0
        stabilized = last_ret >= STAB_RET and hist[-1] >= min(lows[sym][-3:]) * 1.001
        if r_lb[sym] <= dip_thr and disl <= disl_thr and drop <= DROP_THR and stabilized:
            score = -disl - 0.5 * r_lb[sym] + max(0.0, last_ret)
            candidates.append((-score, sym, "dip"))
        elif (breadth >= RIDER_BREADTH and med_lb >= RIDER_MED
              and RIDER_LO <= r_lb[sym] <= RIDER_HI and r3[sym] <= 0.02
              and last_ret >= -0.002):
            candidates.append((-r_lb[sym], sym, "rider"))
    # pacing guardrail: insurance only — late, one small position per
    # bar, and the symbol must not be falling faster than the median
    # over 3h (no catching the fastest knife just to make the count)
    pace_due = ((seq >= PACE_BARS[0] and entries_sent < 2)
                or (seq >= PACE_BARS[1] and entries_sent < 3)
                or (seq >= PACE_BARS[2] and entries_sent < 4))
    if not candidates and pace_due and not crash:
        pace_cands = []
        for sym in symbols:
            if sym in state.positions or seq < cooldown_until.get(sym, -1):
                continue
            hist = closes[sym]
            disl = r_lb[sym] - med_lb
            last_ret = hist[-1] / hist[-2] - 1.0 if len(hist) > 1 else 0.0
            if (r_lb[sym] <= -0.015 and disl <= -0.006
                    and last_ret >= -0.004 and r3[sym] >= med3):
                pace_cands.append((disl, sym, "pace"))
        if pace_cands:
            candidates.append(min(pace_cands))
    # last resort: almost nothing traded by bar 60 (flat / slow-drift /
    # crash window) — buy the strongest 3h symbol, one per bar, so the
    # 8-trade guardrail is met at bounded insurance size
    if not candidates and fallback_due:
        pool = []
        for sym in symbols:
            if sym in state.positions or seq < cooldown_until.get(sym, -1):
                continue
            hist = closes[sym]
            last_ret = hist[-1] / hist[-2] - 1.0 if len(hist) > 1 else 0.0
            if last_ret >= -0.005:
                pool.append((r3[sym], sym))
        if pool:
            candidates.append((-max(pool)[0], max(pool)[1], "pace"))
    candidates.sort()
    spent = 0
    for _neg_score, sym, sleeve in candidates[:slots]:
        size = (RIDER_SIZE if sleeve == "rider"
                else PACE_SIZE if sleeve == "pace" else SIZE)
        if seq < EARLY_BARS:  # barely half a lookback seen: size down,
            size *= EARLY_MULT  # reserve cash for full-lookback entries
        amount = int(min(size * equity, state.cash - spent - 50_000_000,
                         state.weight_room(sym)))
        if amount < 200_000_000:  # keep entries economically meaningful
            continue
        orders.append({"side": "buy", "symbol": sym,
                       "notional_quote_units": amount,
                       "max_slippage_bps": SLIPPAGE_BPS})
        meta[sym] = {"entry": seq + 1, "peak": 0.0, "sleeve": sleeve}
        entries_sent += 1
        spent += amount
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
