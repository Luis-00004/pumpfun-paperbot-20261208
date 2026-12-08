# Pump.fun 6H Paper Bot Sprint — Graduation Runner

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/Luis-00004/pumpfun-paperbot-20261208/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/Luis-00004/pumpfun-paperbot-20261208/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

A deterministic paper-trading bot for the make.fun bounty
`u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8` (10 SOL paper capital,
6h pump.fun replay, ranked by net PnL). Python 3.13, standard library only.
Entry point: `main.py` (the harness runs `python3 -P -s main.py`); the
protocol shim is vendored byte-identical from the kit at
`vendor/makefun_bot.py`.

## Angle: graduation runner

Enter **only** bonding curves in the final stretch before graduation, and
size by proximity to it. The graduation threshold is measured, not guessed:
in the frozen dev dataset every one of the 35 completions lands at exactly
**85.005 SOL** of real reserves (min = median = max). This bot buys a coin
the first time its real SOL reserves cross into the late-stage band
**[22, 78) SOL**, with size scaled by distance to graduation
(0.05 SOL at 22–30 SOL, 0.08 at 30–50, 0.10 at 50–70, 0.12 at 70+).
It never touches young unproven coins.

Two measurements from the dev data shape the rest:

- **Single-trade rug dumps.** After a band entry, coins spike first
  (median peak +27% within 5 min) and then dump (median price −65% at
  +5 min). The worst losses are one trade dumping −60% to −70%, which no
  stop-loss can catch — the exit fills two slots after the decision.
  What predicts the dump is *who* did the buying: when one buyer supplied
  most of the buy volume, that buyer is the one who dumps. So every entry
  is scored on buyer concentration at the crossing trade: the top buyer's
  share of all buy volume since creation, and of the last 20 trades.
  Broad buying (top-1 ≤ 15% overall and ≤ 30% recent) gets full size and
  a +25% take-profit / −12% stop-loss / −25% trailing stop / ~16 min
  time-stop, so it can ride the completion leg. Whale-dominated buying
  gets a 0.015 SOL scout size with a quick +8% / −8% exit — it still
  counts toward the 20-coin round-trip guardrail while risking almost
  nothing.
- **Exits are checked against every trade inside a batch**, not just the
  batch-end price: these coins spike and dump inside a single slot, and a
  batch-end-only check misses both. Entries are likewise evaluated trade
  by trade, at the crossing trade's own reserves and buyer mix.

One entry per mint, decided once. Fully deterministic (integer arithmetic
only, no clock, environment, or unseeded randomness).

## Backtest (faithful replay of the dev dataset, 24h Nov 2–3 2026)

A Python port of the kit's replay engine (same AMM math, fees, latency,
failure draw, completion closes, and flattening) drove `main.py` over the
full frozen dev window (128,058 events, 1,222 mints, 35 completions).

| Window | Net PnL | Distinct mints (≥0.01 SOL round trips) | Win rate | Max drawdown | Fills |
|---|---|---|---|---|---|
| Full 24h | **+40,801,495 lamports (+0.0408 SOL)** | **114** | 38.6% | 0.69% | 228 (114 buys / 114 sells) |
| 6h slice 0 | +31,233,250 (+0.0312 SOL) | 22 | 41% | 0.26% | 44 |
| 6h slice 1 | +15,561,303 (+0.0156 SOL) | 21 | 52% | 0.52% | 41 |
| 6h slice 2 | +17,237,627 (+0.0172 SOL) | 45 | 29% | 0.51% | 90 |
| 6h slice 3 | −23,180,287 (−0.0232 SOL) | 27 | 48% | 0.44% | 54 |

- 6h slices are the relevant unit (the final phase is one 6h window):
  3 of 4 slices positive, every slice clears the 20-coin guardrail.
- Seed sensitivity (full 24h, same replies logic): seed `1` → +0.0234 SOL,
  seed `7` → +0.0175 SOL — positive across seeds, not seed-lucky.
- **Net PnL at 2x fees: −63,709,529 lamports (−0.0637 SOL)** — the edge is
  thin and does not survive doubled fees; reported honestly.
- 4 failed transactions (seeded 2% draw) and 1 rejection (`token_complete`:
  a buy resolving after its coin completed); no protocol errors.
- **Determinism:** two full runs over stdio produced byte-identical action
  logs (63,369 replies each, sha256
  `674ab406f04adc7e0ba3e37dbc2159f0acb8e5e7f92197734bcfcf2d04fcf517`).

## Files

- `main.py` — the bot (291 lines, stdlib only).
- `vendor/makefun_bot.py` — kit SDK shim, byte-identical
  (sha256 `b6f8e7e6210a761c5bfa661e03261d83289dc407eb2cf45608a44a3fd6ddae29`).
- `README.md` — this file.
- `LICENSE` — MIT.
