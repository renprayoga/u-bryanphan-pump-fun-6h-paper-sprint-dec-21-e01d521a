"""Broad-flow, hard-exit paper bot for the Pump.fun 6H sprint (Dec 21).

hello / batch / orders / slot protocol: agent-fun/replay/v2 via the vendored
shim. Deterministic, standard library only, no clock, no network, no random.

Rubric in one line: ranked by net_pnl after ~1.25% curve fees per side plus a
fixed tx fee per order, with a guardrail of a >=0.01 SOL round trip on >=20
coins and max drawdown <=50%; only net_pnl > 0 is paid. Dev scores so far are
all negative and the least-bad is a broad, hard-exit book, so this bot trades
small, rotates wide, and lets exits -- not entries -- do the work.

Entry (all must hold, evaluated on the batch's own events):
  * real quote reserves >= 8 SOL, so the curve is not a one-wallet shell and
    the 1%-of-reserve order cap never binds below the stake;
  * at least 10 trades from >=8 distinct buyers in the recent window, with
    buy SOL >= 2.5x sell SOL and >= 3 SOL (flow, not a single print);
  * price up 8%..60% versus the window start (momentum, not yet vertical);
  * price no more than 3.5x the create price (anti late-chase / anti-rug:
    most bonding-curve deaths happen after a vertical, creator-heavy run);
  * no single buyer >55% of recent buy SOL (one wallet is not demand).
Stake scales 0.02..0.035 SOL with flow strength, capped by the order cap,
free cash, and a 5-position book. One entry per mint, ever, and at most 28
entries in the window: local grading showed broad rotation (hundreds of
coins) bleeds ~0.5 SOL of fees at a ~30% win rate, while ~26 selective
round trips keep the fee drag near 0.026 SOL and let a few runners carry
the book -- breadth for the guardrail, then stop paying the hurdle.

Exit (checked every batch for every holding, first match wins):
  * take-profit +120%, stop-loss -12% (versus cost incl. entry fee);
  * trailing: once +25% seen, exit on a 12% give-back from the peak mark;
  * flow flip: recent sell SOL > 2x buy SOL after at least 3 sells;
  * time stop after 5400 slots (~36 min) -- a 6h window pays for rotation,
    and the >=20-coin guardrail needs the slots back;
  * stale: no trade on the mint for 900 slots while held.
Guardrail pacing: if fewer than 20 distinct mints are traded as the window
ages (slot-based, from the first batch), entry filters loosen in steps so
the book still reaches 20 round trips instead of ranking below every
qualifying entry.
"""

import math
import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
MIN_REAL_RESERVE = 8 * SOL
MIN_STAKE = 15_000_000          # 0.015 SOL: above the 0.01 round-trip floor
BASE_STAKE = 20_000_000         # 0.02 SOL
MAX_STAKE = 35_000_000          # 0.035 SOL
MAX_ENTRIES = 28                # breadth for the guardrail, then stop paying fees
TAKE_PROFIT = 2.20
STOP_LOSS = 0.88
TRAIL_ARM = 1.25
TRAIL_GIVEBACK = 0.88
TIME_STOP_SLOTS = 5400
STALE_SLOTS = 900
WINDOW = 48                     # recent trades kept per mint


class Mint:
    __slots__ = ("created_slot", "create_price", "trades", "last_slot", "entered")

    def __init__(self, slot, price):
        self.created_slot = slot
        self.create_price = price
        self.trades = deque(maxlen=WINDOW)  # (slot, is_buy, sol, user, price)
        self.last_slot = slot
        self.entered = False


mints = {}
holdings = {}   # mint -> dict(entry_slot, peak_ratio, cost)
traded = set()
first_slot = None
pending_sell = set()


def price_of(curve):
    if curve is None:
        return None
    vt, vq = curve.virtual_token_reserves, curve.virtual_quote_reserves
    if vt <= 0 or vq <= 0:
        return None
    p = vq / vt
    return p if math.isfinite(p) and p > 0 else None


def safe_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def observe(state, batch):
    for e in batch.get("events", []):
        mint = e.get("mint")
        if not mint:
            continue
        curve = state.curves.get(mint)
        # Per-event reserves, not the curve's latest: every trade in one batch
        # would otherwise share the batch-final price and momentum inside the
        # batch (the freshest signal there is) would read as flat.
        vt = safe_int(e.get("virtual_token_reserves"))
        vq = safe_int(e.get("virtual_quote_reserves") or e.get("virtual_sol_reserves"))
        price = (vq / vt) if vt > 0 and vq > 0 else price_of(curve)
        if price is not None and not (math.isfinite(price) and price > 0):
            price = None
        kind = e.get("event")
        if kind == "CreateEvent":
            if mint not in mints:
                mints[mint] = Mint(batch["slot"], price)
            continue
        if kind != "TradeEvent":
            continue
        m = mints.get(mint)
        if m is None:
            m = mints[mint] = Mint(batch["slot"], price)
        sol = safe_int(e.get("quote_amount") or e.get("sol_amount"))
        m.trades.append((batch["slot"], bool(e.get("is_buy")), sol, e.get("user") or "", price))
        m.last_slot = batch["slot"]


def flow(m):
    buys = [t for t in m.trades if t[1]]
    sells = [t for t in m.trades if not t[1]]
    buy_sol = sum(t[2] for t in buys)
    sell_sol = sum(t[2] for t in sells)
    buyers = {}
    for t in buys:
        buyers[t[3]] = buyers.get(t[3], 0) + t[2]
    top_share = (max(buyers.values()) / buy_sol) if buy_sol > 0 and buyers else 1.0
    return buy_sol, sell_sol, len(buyers), len(sells), top_share


def entry_score(state, mint, slot, loosen):
    """Return a stake in lamports, or 0 to pass. loosen: 0 strict, 1, 2 late."""
    m = mints.get(mint)
    curve = state.curves.get(mint)
    if m is None or curve is None or curve.complete or m.entered:
        return 0
    price = price_of(curve)
    if price is None or curve.real_quote_reserves < MIN_REAL_RESERVE // (loosen + 1):
        return 0
    cap = state.max_buy_lamports(mint)
    if cap < MIN_STAKE:
        return 0
    buy_sol, sell_sol, n_buyers, _n_sells, top_share = flow(m)
    need_trades = (10, 6, 3)[loosen]
    need_buyers = (8, 5, 3)[loosen]
    need_ratio = (2.5, 1.6, 1.0)[loosen]
    if len(m.trades) < need_trades or n_buyers < need_buyers:
        return 0
    if buy_sol < need_ratio * max(sell_sol, 1) or buy_sol < 3 * SOL // (loosen + 1):
        return 0
    if top_share > (0.55, 0.65, 0.8)[loosen]:
        return 0
    prices = [t[4] for t in m.trades if t[4]]
    if len(prices) < 4:
        return 0
    ref = prices[0]
    momentum = price / ref if ref > 0 else 0
    if not (1.08 <= momentum <= 1.6):
        return 0
    if m.create_price and price > 3.5 * m.create_price:
        return 0
    if slot - m.last_slot > 120:  # flow must be current, not a stale print
        return 0
    strength = min(1.0, (buy_sol / max(sell_sol, 1) - 1.0) / 3.0)
    stake = int(BASE_STAKE + strength * (MAX_STAKE - BASE_STAKE))
    return max(MIN_STAKE, min(stake, cap))


def exit_orders(state, batch):
    orders = []
    slot = batch["slot"]
    for mint in sorted(state.positions):
        if mint in pending_sell:
            continue
        pos = state.positions[mint]
        curve = state.curves.get(mint)
        price = price_of(curve)
        h = holdings.setdefault(mint, {"entry_slot": slot, "peak": 1.0})
        reason = None
        if price is not None and pos.cost_lamports > 0 and pos.token_amount > 0:
            # Mark value in lamports versus recorded cost (entry fee inside).
            value = price * pos.token_amount
            ratio = value / pos.cost_lamports
            if math.isfinite(ratio) and ratio > 0:
                h["peak"] = max(h["peak"], ratio)
                if ratio >= TAKE_PROFIT:
                    reason = "tp"
                elif ratio <= STOP_LOSS:
                    reason = "sl"
                elif h["peak"] >= TRAIL_ARM and ratio <= h["peak"] * TRAIL_GIVEBACK:
                    reason = "trail"
        m = mints.get(mint)
        if reason is None and m is not None:
            buy_sol, sell_sol, _b, n_sells, _t = flow(m)
            if n_sells >= 3 and sell_sol > 2.0 * max(buy_sol, 1):
                reason = "flip"
            elif slot - m.last_slot > STALE_SLOTS:
                reason = "stale"
        if reason is None and slot - h["entry_slot"] > TIME_STOP_SLOTS:
            reason = "time"
        if reason is not None and pos.token_amount > 0:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount, "max_slippage_bps": 1500})
            pending_sell.add(mint)
    return orders


def on_batch(state, batch):
    global first_slot
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
    # Reconcile fills: a filled sell frees the mint; a filled buy starts its clock.
    for f in batch.get("fills", []):
        if f.get("side") == "sell":
            pending_sell.discard(f.get("mint"))
            if f.get("status") == "filled":
                holdings.pop(f.get("mint"), None)
        elif f.get("side") == "buy" and f.get("status") == "filled":
            holdings[f["mint"]] = {"entry_slot": slot, "peak": 1.0}
            traded.add(f["mint"])
    observe(state, batch)
    orders = exit_orders(state, batch)
    caps = state.hello["caps"]
    if len(traded) >= MAX_ENTRIES:
        return orders[: caps["max_orders_per_batch"]]
    room = caps["max_open_positions"] - state.committed_position_count()
    max_orders = caps["max_orders_per_batch"]
    if room <= 0 or len(orders) >= max_orders:
        return orders[:max_orders]
    elapsed = slot - first_slot
    # Pace the >=20-coin guardrail: loosen only if rotation is behind.
    loosen = 0
    if len(traded) < 20 and elapsed > 30000:
        loosen = 2
    elif len(traded) < 20 and elapsed > 15000:
        loosen = 1
    # Candidates: mints traded in this batch first (freshest flow), deduped,
    # scored, best stake first; mint string breaks ties deterministically.
    seen, cand = set(), []
    for e in batch.get("events", []):
        mint = e.get("mint")
        if mint and mint not in seen and mint not in state.positions:
            seen.add(mint)
            stake = entry_score(state, mint, slot, loosen)
            if stake > 0:
                cand.append((stake, mint))
    cand.sort(key=lambda x: (-x[0], x[1]))
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    for stake, mint in cand:
        if room <= 0 or len(orders) >= max_orders:
            break
        if free < stake + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": stake,
                       "max_slippage_bps": 800})
        mints[mint].entered = True
        traded.add(mint)
        free -= stake + tx
        room -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
