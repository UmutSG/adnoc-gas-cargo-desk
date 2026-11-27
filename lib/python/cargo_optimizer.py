"""Berth & day re-planning for the Cargo Schedule Risk Desk (small MILP, SciPy only).

Decides which berth and day each horizon cargo loads on, so that:
  - one ship per berth per day, only on open berths of the right product,
  - a ship never loads before it arrives (reported ETA) nor outside laycan + contract flexibility,
  - tank stock stays between the heel (5 %) and the high-level alarm (95 % of capacity),
minimising: days above the alarm level, cargoes pushed out of the horizon, plan changes and
waiting (demurrage) cost. Also simulates the 'do nothing' plan and projects tank levels.
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

HIGH, HEEL = 0.95, 0.05
W_OVER, W_DEFER, W_CHANGE = 1000.0, 5000.0, 20.0     # per kt above alarm / per deferred cargo / per change (k$-equivalent)


def _day_index(d, d1):
    return (pd.Timestamp(d).date() - d1).days + 1


def prepare(cargo, berths, calendar, tanks, contracts, d1, horizon=14):
    """cargo: one row per horizon cargo with planned_berth, planned_date, laycan_start/end, eta (date), quantity_t,
    product, buyer_id. Returns a dict used by optimise()/simulate()."""
    c = cargo.merge(contracts[["buyer_id", "laycan_flex_days", "demurrage_usd_per_day"]], on="buyer_id", how="left").copy()
    c["planned_day"] = c["planned_date"].map(lambda d: _day_index(d, d1))
    c["ls_day"] = c["laycan_start"].map(lambda d: _day_index(d, d1))
    c["le_day"] = c["laycan_end"].map(lambda d: _day_index(d, d1))
    c["eta_day"] = c["eta"].map(lambda d: _day_index(d, d1))
    open_ = {(row.berth_id, _day_index(row.date, d1)) for row in calendar.itertuples() if row.berth_status == "Open"}
    t = tanks.groupby("product").agg(capacity_t=("capacity_t", "sum"), opening_stock_t=("opening_stock_t", "sum"),
                                      daily_production_t=("daily_production_t", "sum")).reset_index()
    return dict(c=c.reset_index(drop=True), berths=berths, open=open_, tanks=t, d1=d1, H=horizon)


def _earliest(row):
    return max(row.eta_day, row.ls_day, 1)


def simulate(m):
    """'Do nothing': each cargo waits for its planned berth (queue in planned order) and its ship's arrival."""
    c, taken, out = m["c"].sort_values(["planned_day", "cargo_id"]), set(), []
    for row in c.itertuples():
        d = max(row.planned_day, row.eta_day)
        while d <= m["H"] and ((row.planned_berth, d) not in m["open"] or (row.planned_berth, d) in taken):
            d += 1
        load = d if d <= m["H"] else None
        if load:
            taken.add((row.planned_berth, load))
        out.append(dict(cargo_id=row.cargo_id, berth_id=row.planned_berth if load else None, load_day=load))
    return pd.DataFrame(out)


def optimise(m, fixed=None, closed=None):
    """fixed: {cargo_id: (berth_id, day)} kept as is; closed: {(berth_id, day)} extra closures."""
    fixed, closed = fixed or {}, set(closed or [])
    c, H = m["c"], m["H"]
    opts = []                                            # (cargo idx, berth, day)
    for i, row in c.iterrows():
        bs = m["berths"][m["berths"]["product"] == row["product"]]["berth_id"]
        lo, hi = _earliest(row), min(row.le_day + int(row.laycan_flex_days), H)
        for b in bs:
            for d in range(lo, hi + 1):
                if (b, d) in m["open"] and (b, d) not in closed:
                    if row.cargo_id in fixed and fixed[row.cargo_id] != (b, d):
                        continue
                    opts.append((i, b, d))
    nx, nc = len(opts), len(c)
    prods = list(m["tanks"]["product"])
    nover = len(prods) * H
    n = nx + nc + nover                                  # x | defer | over
    cost = np.zeros(n)
    for k, (i, b, d) in enumerate(opts):
        row = c.loc[i]
        changed = (b, d) != (row.planned_berth, row.planned_day)
        wait = max(d - _earliest(row), 0)
        cost[k] = W_CHANGE * changed + 2.0 * abs(d - row.planned_day) * changed + wait * row.demurrage_usd_per_day / 1000
    cost[nx:nx + nc] = W_DEFER
    cost[nx + nc:] = W_OVER
    A, lo, hi = [], [], []
    for i in range(nc):                                  # each cargo once (or deferred)
        a = np.zeros(n); a[nx + i] = 1
        for k, o in enumerate(opts):
            if o[0] == i: a[k] = 1
        A.append(a); lo.append(1); hi.append(1)
    for key in {(o[1], o[2]) for o in opts}:             # one ship per berth-day
        a = np.zeros(n)
        for k, o in enumerate(opts):
            if (o[1], o[2]) == key: a[k] = 1
        A.append(a); lo.append(0); hi.append(1)
    for p_i, trow in m["tanks"].iterrows():              # stock between heel and alarm (+ overflow)
        cap = trow.capacity_t / 1000
        for d in range(1, H + 1):
            a = np.zeros(n)
            for k, (i, b, dd) in enumerate(opts):
                if c.loc[i, "product"] == trow["product"] and dd <= d: a[k] = c.loc[i, "quantity_t"] / 1000
            base = (trow.opening_stock_t + trow.daily_production_t * d) / 1000
            a_over = a.copy(); a_over[nx + nc + p_i * H + d - 1] = 1
            A.append(a_over); lo.append(base - HIGH * cap); hi.append(np.inf)   # base - lifted <= HIGH*cap + over
            A.append(a); lo.append(-np.inf); hi.append(base - HEEL * cap)        # base - lifted >= HEEL*cap
    res = milp(cost, constraints=LinearConstraint(np.array(A), lo, hi), integrality=np.r_[np.ones(nx + nc), np.zeros(nover)],
               bounds=Bounds(0, np.r_[np.ones(nx + nc), np.full(nover, np.inf)]), options={"time_limit": 30})
    if res.x is None:
        raise RuntimeError(f"optimiser found no plan: {res.message}")
    plan = {c.loc[i, "cargo_id"]: (b, d) for k, (i, b, d) in enumerate(opts) if res.x[k] > 0.5}
    out = [dict(cargo_id=cid, berth_id=plan.get(cid, (None, None))[0], load_day=plan.get(cid, (None, None))[1]) for cid in c.cargo_id]
    return pd.DataFrame(out), float(res.fun)


def project(m, plan, scenario):
    """Daily tank level per product for a plan (cargo_id, load_day)."""
    q = m["c"].set_index("cargo_id")
    rows = []
    for _, t in m["tanks"].iterrows():
        level = t.opening_stock_t
        for d in range(1, m["H"] + 1):
            lifted = sum(q.loc[r.cargo_id, "quantity_t"] for r in plan.itertuples()
                         if r.load_day == d and q.loc[r.cargo_id, "product"] == t["product"])
            level += t.daily_production_t - lifted
            rows.append(dict(scenario=scenario, product=t["product"], day=d, date=str(m["d1"] + timedelta(days=d - 1)),
                             production_t=t.daily_production_t, lifted_t=lifted, level_t=level, capacity_t=t.capacity_t,
                             fill_pct=round(100 * level / t.capacity_t, 1), alarm_pct=HIGH * 100,
                             above_alarm=bool(level > HIGH * t.capacity_t)))
    return pd.DataFrame(rows)


def compare(m, before, after, optimised):
    """One row per cargo: planned vs do-nothing vs optimised, with waiting days and demurrage."""
    c = m["c"].set_index("cargo_id")
    rows = []
    for cid in c.index:
        row = c.loc[cid]
        a = after.set_index("cargo_id").loc[cid]
        o = optimised.set_index("cargo_id").loc[cid]
        e = max(row.eta_day, row.ls_day)
        wa = (a.load_day - e) if pd.notna(a.load_day) else None
        wo = (o.load_day - e) if pd.notna(o.load_day) else None
        rows.append(dict(cargo_id=cid, product=row["product"], buyer_id=row.buyer_id,
                         planned_berth=row.planned_berth, planned_date=str(m["d1"] + timedelta(days=int(row.planned_day) - 1)),
                         donothing_berth=a.berth_id, donothing_date=str(m["d1"] + timedelta(days=int(a.load_day) - 1)) if pd.notna(a.load_day) else None,
                         optimised_berth=o.berth_id, optimised_date=str(m["d1"] + timedelta(days=int(o.load_day) - 1)) if pd.notna(o.load_day) else None,
                         changed=(o.berth_id, o.load_day) != (row.planned_berth, row.planned_day),
                         donothing_wait_days=max(wa, 0) if wa is not None else None, optimised_wait_days=max(wo, 0) if wo is not None else None,
                         demurrage_usd_per_day=row.demurrage_usd_per_day,
                         donothing_demurrage_usd=max(wa or 0, 0) * row.demurrage_usd_per_day,
                         optimised_demurrage_usd=max(wo or 0, 0) * row.demurrage_usd_per_day))
    return pd.DataFrame(rows)
