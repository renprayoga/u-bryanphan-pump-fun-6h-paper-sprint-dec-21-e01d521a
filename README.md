# Broad Flow, Hard Exits — Dec 21 Sprint

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/renprayoga/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/renprayoga/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)

Deterministic paper-trading bot for the 6-hour Pump.fun replay: 10 SOL paper,
ranked by `net_pnl` after fees, guardrail of a ≥0.01 SOL round trip on ≥20
coins and ≤50% drawdown, only `net_pnl > 0` paid.

## Strategy report (Top-5 protocol)

- **Rubric:** the fee hurdle (~1.25% per side plus a fixed tx fee per order)
  punishes churn and large stakes on illiquid curves; the 20-coin guardrail
  punishes sitting in cash. The paid region is small-stake breadth with
  disciplined exits, not conviction sizing.
- **Leaderboard pattern (dev, pattern only):** the few scored dev entries are
  all negative; the least-bad is a broad-flow, hard-exit book, while
  concentrated momentum probes lose several SOL. This entry follows the
  broad/hard-exit shape with its own filters and parameters, written from
  scratch.
- **Entries:** real reserves ≥8 SOL, ≥10 recent trades from ≥8 distinct
  buyers, buy SOL ≥2.5× sell SOL and ≥3 SOL, no buyer >55% of buy flow,
  momentum +8%..+60% over the recent window, price ≤3.5× create price (anti
  late-chase), flow current within 120 slots. Stake 0.02–0.035 SOL scaled by
  flow strength; one entry per mint and at most 28 entries — local grading
  showed hundreds of round trips bleed ~0.5 SOL of fees at a ~30% win rate,
  while ~26 selective ones keep fee drag near 0.026 SOL.
- **Exits:** take-profit +120%, stop-loss −12%, trailing exit after +25% on a
  12% give-back, sell-flow flip, 5400-slot time stop, 900-slot stale exit.
- **Local grade (dev kit, process driver):** net PnL −0.037 SOL over 26
  coins / 52 fills, win rate 27%, max drawdown 1.0%, guardrails met,
  reproduced byte-for-byte. Dev does not predict the final 6h window; the
  shape (small stakes, capped entries, runners allowed to run) is the bet.
- **Guardrail pacing:** entry filters loosen in two steps if fewer than 20
  distinct mints are traded as the window ages, so breadth is met without
  forcing bad early trades.
- **Edge cases:** empty batches, zero/NaN reserves, illiquid curves and
  missing fields all resolve to "no order" — prices are validated finite and
  positive before any arithmetic, and every amount is an int lamport value.

## How to run

```sh
PYTHONHASHSEED=0 python3 -P -s main.py   # speaks agent-fun/replay/v2 on stdin/stdout
```

`main.py` is Python standard library only; `vendor/makefun_bot.py` is the
kit's Python SDK shim, copied unchanged. No network, no clock, no randomness:
the two grading executions produce byte-identical action logs.

## Bounty

- Bounty: [Pump.fun 6H Paper Sprint (Dec 21)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)
- Prize: $2, top 10 beating the house baseline — deadline 2026-12-21T16:15:00Z
