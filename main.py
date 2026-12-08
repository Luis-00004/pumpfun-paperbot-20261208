"""Graduation-runner paper bot for the Pump.fun 6H Paper Bot Sprint (make.fun).

Angle: enter ONLY bonding curves in the final stretch before graduation.
The graduation threshold was derived from the frozen dev dataset: all 35
completions land at exactly 85.005 SOL of real reserves (min = median = max),
so the threshold is 85 SOL, not a guess. This bot buys a coin the first time
its real SOL reserves cross into the late-stage band [22, 78) SOL -- far above
young-coin territory -- with size scaled by proximity to graduation.

Two findings from the dev data shape the rest of the design:

1. Single-trade rug dumps. After a band entry, coins spike first (median peak
   +27% within 5 min) and then dump (median price -65% at +5 min); the worst
   losses come from one trade dumping -60% to -70%, which no stop-loss can
   catch because the exit fills two slots after the decision. What predicts
   the dump is WHO did the buying: when a single buyer supplied most of the
   buy volume, that buyer is the one who dumps. When buying is broad-based,
   coins hold up and ride toward graduation. So every entry is scored on
   buyer concentration -- the top buyer's share of all buy volume since
   creation, and of the last 20 trades -- measured at the crossing trade
   itself. Broad buying (top-1 <= 15% overall and <= 30% recent) gets full
   size and a +25% take-profit with a -12% stop-loss, a -25% trailing stop
   and a ~16 min time-stop, so it can ride the completion leg.
   Whale-dominated buying gets a 0.015 SOL scout size with a quick +8% /
   -8% exit: it still counts toward the 20-coin round-trip guardrail while
   risking almost nothing.

2. Exits are checked against every trade inside a batch, not just the
   batch-end price: these coins spike and dump inside a single slot, and a
   batch-end-only check misses the spike that should have triggered the
   take-profit (and the dump that should have triggered the stop). Entries
   are likewise evaluated trade by trade, at the crossing trade's own
   reserves and buyer mix.

One entry per mint, decided once. Fully deterministic: integer arithmetic
only, no clock, no environment, no unseeded randomness; dict iteration is
insertion-ordered. Stdlib only.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

SOL = makefun_bot.LAMPORTS_PER_SOL

PARAMS = {
    # Late-stage band, in SOL of real reserves (graduation threshold: 85.005 SOL).
    "band_low_sol": 22.0,
    "band_high_sol": 78.0,
    # (reserves below this, size) -- closer to graduation = larger size (full tier).
    "size_tiers_sol": ((30.0, 0.05), (50.0, 0.08), (70.0, 0.10), (float("inf"), 0.12)),
    # Scout size for whale-dominated entries (still >= the 0.01 SOL guardrail).
    "scout_sol": 0.015,
    # Buyer-concentration gate for the full tier (basis points of buy volume).
    "whale_top1_all_bps": 1500,  # top buyer <= 15% of all buy volume since creation
    "whale_top1_win_bps": 3000,  # top buyer <= 30% of buy volume in the last 20 trades
    "window_trades": 20,
    # Full-tier exits: ride the completion leg, bank at +25%.
    "filt_tp_bps": 2500,
    "filt_sl_bps": 1200,
    "filt_trail_bps": 2500,
    "filt_hold_slots": 4500,   # ~16 min at the dev window's 4.67 slots/s
    # Scout exits: quick in-and-out.
    "scout_tp_bps": 800,
    "scout_sl_bps": 800,
    "scout_trail_bps": 2500,
    "scout_hold_slots": 2250,  # ~8 min
    "max_slippage_bps": 10000,  # wide open: never slippage-reject a fast mover
    "min_buy_sol": 0.01,  # a round trip only counts toward the guardrail at >= 0.01 SOL
}


def make_on_batch(params=None):
    """Build the on_batch callback. `params` overrides PARAMS (backtest tuning)."""
    p = dict(PARAMS)
    if params:
        p.update(params)

    def _lamports(x):
        return 10 ** 30 if x == float("inf") else int(x * SOL)

    band_low = _lamports(p["band_low_sol"])
    band_high = _lamports(p["band_high_sol"])
    tiers = [(_lamports(r), _lamports(s)) for r, s in p["size_tiers_sol"]]
    scout_size = _lamports(p["scout_sol"])
    top1_all_max = p["whale_top1_all_bps"]
    top1_win_max = p["whale_top1_win_bps"]
    window_n = p["window_trades"]
    filt_tp = p["filt_tp_bps"]
    filt_sl = p["filt_sl_bps"]
    filt_trail = p["filt_trail_bps"]
    filt_hold = p["filt_hold_slots"]
    scout_tp = p["scout_tp_bps"]
    scout_sl = p["scout_sl_bps"]
    scout_trail = p["scout_trail_bps"]
    scout_hold = p["scout_hold_slots"]
    slip = p["max_slippage_bps"]
    min_buy = _lamports(p["min_buy_sol"])

    decided = set()  # mints already entered (or skipped for good)
    track = {}  # mint -> {peak_vq, peak_vt, fill_slot, tp_bps, sl_bps, trail_bps, hold_slots}
    pending_exits = {}  # mint -> exit params of a buy sent but not yet filled
    buyvol = {}  # mint -> {user: buy lamports since creation}
    buytot = {}  # mint -> total buy lamports since creation
    win = {}  # mint -> deque[(user, sol_lamports, is_buy)] of the last window_n trades

    def size_for(rq):
        for cap_res, size in tiers:
            if rq < cap_res:
                return size
        return tiers[-1][1]

    def is_broad(mint):
        """True when buying is broad-based: no single buyer dominates."""
        tot = buytot.get(mint, 0)
        if tot <= 0:
            return False
        vols = buyvol.get(mint, {})
        if not vols:
            return False
        if max(vols.values()) * 10000 // tot > top1_all_max:
            return False
        w = win.get(mint)
        if not w:
            return False
        wbuy = {}
        wtot = 0
        for user, sol, is_buy in w:
            if is_buy:
                wbuy[user] = wbuy.get(user, 0) + sol
                wtot += sol
        if wtot <= 0:
            return False
        return max(wbuy.values()) * 10000 // wtot <= top1_win_max

    def drop_trackers(mint):
        buyvol.pop(mint, None)
        buytot.pop(mint, None)
        win.pop(mint, None)

    def on_batch(state, batch):
        # 1. Fold this batch's fills: record entries, drop closed positions.
        for f in batch["fills"]:
            if f["status"] != "filled":
                continue
            if f["side"] == "buy":
                ex = pending_exits.pop(f["mint"], {"tp_bps": filt_tp, "sl_bps": filt_sl,
                                                    "trail_bps": filt_trail, "hold_slots": filt_hold})
                track[f["mint"]] = {"peak_vq": None, "peak_vt": None, "fill_slot": f["slot"],
                                    "tp_bps": ex["tp_bps"], "sl_bps": ex["sl_bps"],
                                    "trail_bps": ex["trail_bps"], "hold_slots": ex["hold_slots"]}
            else:
                track.pop(f["mint"], None)

        # 2. Group this batch's trades by mint (for intra-batch exit checks).
        trades_by_mint = {}
        for e in batch["events"]:
            if e["event"] == "TradeEvent":
                trades_by_mint.setdefault(e["mint"], []).append(e)

        orders = []

        # 3. Exits: check every trade price inside this batch, then the batch-end
        #    curve price, so intra-slot spikes and dumps are not missed.
        for mint in list(track.keys()):
            holding = state.positions.get(mint)
            if holding is None:
                track.pop(mint, None)
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            tr = track[mint]
            cost = holding.cost_lamports
            toks = holding.token_amount
            points = [(int(e["virtual_quote_reserves"]), int(e["virtual_token_reserves"]))
                      for e in trades_by_mint.get(mint, [])]
            points.append((curve.virtual_quote_reserves, curve.virtual_token_reserves))
            hit = False
            for vq, vt in points:
                if vt <= 0 or vq <= 0:
                    continue
                if tr["peak_vq"] is None:
                    tr["peak_vq"], tr["peak_vt"] = vq, vt
                elif vq * tr["peak_vt"] > tr["peak_vq"] * vt:
                    tr["peak_vq"], tr["peak_vt"] = vq, vt
                # TP: vq/vt >= (cost/toks) * (10000 + tp) / 10000
                if tr["tp_bps"] > 0 and vq * toks * 10000 >= cost * vt * (10000 + tr["tp_bps"]):
                    hit = True
                    break
                # SL: vq/vt <= (cost/toks) * (10000 - sl) / 10000
                if vq * toks * 10000 <= cost * vt * (10000 - tr["sl_bps"]):
                    hit = True
                    break
                # Trail: vq/vt <= (peak_vq/peak_vt) * (10000 - trail) / 10000
                if vq * tr["peak_vt"] * 10000 <= tr["peak_vq"] * vt * (10000 - tr["trail_bps"]):
                    hit = True
                    break
            if not hit and state.slot - tr["fill_slot"] > tr["hold_slots"]:
                hit = True
            if not hit:
                continue
            if any(po.order["side"] == "sell" and po.order["mint"] == mint
                   for po in state.pending.values()):
                continue  # a sell is already in flight on this mint
            orders.append({"side": "sell", "mint": mint, "token_amount": toks,
                           "max_slippage_bps": slip})

        # 4. Entries, trade by trade: update the buyer-concentration trackers
        #    incrementally and judge the crossing at the crossing trade itself.
        caps = state.hello["caps"]
        max_orders = caps["max_orders_per_batch"]
        max_positions = caps["max_open_positions"]
        tx = state.tx_fee_lamports()
        free = state.free_cash_lamports()
        buys_this_batch = 0
        for e in batch["events"]:
            if e["event"] == "CompleteEvent":
                drop_trackers(e["mint"])
                continue
            if e["event"] != "TradeEvent":
                continue
            mint = e["mint"]
            sol = int(e["sol_amount"])
            is_buy = e["is_buy"]
            d = win.get(mint)
            if d is None:
                d = deque(maxlen=window_n)
                win[mint] = d
            d.append((e["user"], sol, is_buy))
            if is_buy:
                bv = buyvol.get(mint)
                if bv is None:
                    bv = {}
                    buyvol[mint] = bv
                bv[e["user"]] = bv.get(e["user"], 0) + sol
                buytot[mint] = buytot.get(mint, 0) + sol
            if len(orders) >= max_orders:
                continue
            if mint in decided or mint in track:
                continue
            rq = int(e["real_sol_reserves"])
            if rq < band_low:
                continue
            if rq >= band_high:
                decided.add(mint)  # ran past the usable stretch; never chase the top tick
                drop_trackers(mint)
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                if curve is not None and curve.complete:
                    decided.add(mint)
                    drop_trackers(mint)
                continue
            if state.committed_position_count() + buys_this_batch >= max_positions:
                continue  # slot full: leave undecided, retry on its next trade
            broad = is_broad(mint)
            if broad:
                size = size_for(rq)
                tp_bps, sl_bps, trail_bps, hold = filt_tp, filt_sl, filt_trail, filt_hold
            else:
                size = scout_size
                tp_bps, sl_bps, trail_bps, hold = scout_tp, scout_sl, scout_trail, scout_hold
            cap = state.max_buy_lamports(mint)
            amount = size if size <= cap else cap
            if amount < min_buy:
                decided.add(mint)
                drop_trackers(mint)
                continue
            if free < amount + tx:
                continue
            decided.add(mint)
            drop_trackers(mint)
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": slip})
            buys_this_batch += 1
            free -= amount + tx
            # remember which exit set this position uses once its buy fills
            pending_exits[mint] = {"tp_bps": tp_bps, "sl_bps": sl_bps,
                                   "trail_bps": trail_bps, "hold_slots": hold}
        return orders

    return on_batch


if __name__ == "__main__":
    makefun_bot.run(make_on_batch(PARAMS))
