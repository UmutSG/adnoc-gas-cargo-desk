# replan_berths: what-if re-plan of the 14-day berth schedule (scenario "after") with the project
# library cargo_optimizer. Read-only: reads the same inputs as recipe optimise_berth_plan, writes nothing.
import json
from datetime import date, timedelta

import dataiku
import pandas as pd
from dataiku.llm.agent_tools import BaseAgentTool

import cargo_optimizer as co


def _load():
    v = dataiku.get_custom_variables()
    d1 = date.fromisoformat(v.get("horizon_start", "2026-12-07"))
    thr = float(v.get("risk_threshold", "0.55"))
    risk = dataiku.Dataset("cargo_risk").get_dataframe()
    berths = dataiku.Dataset("berths").get_dataframe()
    calendar = dataiku.Dataset("berth_calendar").get_dataframe()
    tanks = dataiku.Dataset("tanks").get_dataframe()
    buyers = dataiku.Dataset("buyer_contracts").get_dataframe()
    for col in ("planned_date", "laycan_start", "laycan_end", "eta_date"):
        risk[col] = pd.to_datetime(risk[col]).dt.date.astype(str)
    calendar["date"] = pd.to_datetime(calendar["date"]).dt.date.astype(str)
    risk["eta"] = risk["eta_date"]
    risk["delay_risk"] = risk["proba_1"].round(3)
    risk["at_risk"] = risk["delay_risk"] >= thr
    c = risk[risk.scenario == "after"].drop(columns=["laycan_flex_days", "demurrage_usd_per_day"], errors="ignore")
    m = co.prepare(c, berths, calendar[calendar.scenario == "after"], tanks, buyers, d1)
    return m, d1


def _day(d, d1):
    return (date.fromisoformat(str(d)[:10]) - d1).days + 1


def _date(day, d1):
    return str(d1 + timedelta(days=int(day) - 1))


def _tank_summary(proj):
    out = {}
    for p, g in proj.groupby("product"):
        top = g.sort_values(["fill_pct", "day"], ascending=[False, True]).iloc[0]
        alarm = g[g.above_alarm]
        out[p] = {"peak_fill_pct": float(top.fill_pct), "peak_date": top.date,
                  "days_above_95pct_alarm": int(len(alarm)), "alarm_dates": list(alarm.date)}
    return out


def _plan_metrics(m, plan, baseline, d1, label):
    cmp = co.compare(m, baseline, baseline, plan)
    c = m["c"].set_index("cargo_id")
    changed, deferred = [], []
    for r in cmp.itertuples():
        if r.optimised_date is None:
            deferred.append(r.cargo_id)
        if r.changed:
            changed.append({"cargo_id": r.cargo_id, "product": r.product, "buyer": c.loc[r.cargo_id, "buyer_name"],
                            "original_berth": r.planned_berth, "original_date": r.planned_date,
                            "new_berth": r.optimised_berth, "new_date": r.optimised_date,
                            "waiting_days": int(r.optimised_wait_days or 0),
                            "demurrage_usd": int(r.optimised_demurrage_usd)})
    return {"plan": label, "changed_cargoes_vs_original_plan": changed, "number_of_changes": len(changed),
            "total_waiting_days": int(cmp.optimised_wait_days.fillna(0).sum()),
            "total_demurrage_usd": int(cmp.optimised_demurrage_usd.sum()),
            "deferred_cargoes_out_of_horizon": deferred,
            "tanks": _tank_summary(co.project(m, plan, label))}


class ReplanBerths(BaseAgentTool):
    def set_config(self, config, plugin_config):
        self.config = config

    def get_descriptor(self, tool):
        return {
            "description": (
                "What-if re-plan of the 14-day Ruwais/Das berth schedule (from 2026-12-07, disruption scenario) with the "
                "berth optimiser. Use when the user asks to keep a cargo on a berth/date, close a berth on a day, or "
                "'re-plan'. Returns: feasibility notes for each override, cargoes changed vs the original plan, waiting "
                "days and demurrage (USD), deferred cargoes, LPG/LNG/Sulphur peak tank fill % and days above the 95 % "
                "alarm, and the same figures for the published optimised plan for comparison. Read-only: never changes "
                "the published plan."),
            "inputSchema": {
                "$id": "https://dataiku.com/agents/tools/replan-berths/input",
                "type": "object",
                "properties": {
                    "keep_fixed": {"type": "array", "description": "Cargoes to keep on a given berth (and optionally date).",
                                   "items": {"type": "object", "properties": {
                                       "cargo_id": {"type": "string", "description": "e.g. C-114"},
                                       "berth_id": {"type": "string", "description": "e.g. RUW-LPG-B2"},
                                       "date": {"type": "string", "description": "YYYY-MM-DD; omit for earliest open day"}},
                                       "required": ["cargo_id", "berth_id"]}},
                    "close_berths": {"type": "array", "description": "Extra berth closures to simulate.",
                                     "items": {"type": "object", "properties": {
                                         "berth_id": {"type": "string"}, "date": {"type": "string", "description": "YYYY-MM-DD"}},
                                         "required": ["berth_id", "date"]}}},
            },
        }

    def load_sample_query(self, tool):
        return {"input": {"keep_fixed": [{"cargo_id": "C-114", "berth_id": "RUW-LPG-B2", "date": "2026-12-09"}]}}

    def invoke(self, input, trace):
        args = input.get("input", {}) or {}
        trace.attributes["args"] = json.dumps(args)
        try:
            return {"output": json.dumps(self._run(args), default=str)}
        except Exception as e:  # explain instead of failing the agent turn
            return {"output": json.dumps({"error": f"re-plan failed: {e}"})}

    def _run(self, args):
        m, d1 = _load()
        H, c = m["H"], m["c"]
        berth_product = dict(zip(m["berths"].berth_id, m["berths"]["product"]))
        notes, fixed, closed = [], {}, set()

        for cl in args.get("close_berths") or []:
            b, d = cl.get("berth_id"), _day(cl.get("date"), d1)
            if b not in berth_product or not 1 <= d <= H:
                notes.append(f"Ignored closure {cl}: unknown berth or date outside the 14-day horizon.")
                continue
            closed.add((b, d))
            notes.append(f"Simulated closure: {b} on {_date(d, d1)}.")

        for kf in args.get("keep_fixed") or []:
            cid, b = kf.get("cargo_id"), kf.get("berth_id")
            hit = c.index[c.cargo_id == cid]
            if len(hit) == 0:
                notes.append(f"{cid} is not in the 14-day horizon plan; ignored.")
                continue
            i, row = hit[0], c.loc[hit[0]]
            if berth_product.get(b) != row["product"]:
                notes.append(f"{b} cannot load {row['product']} cargo {cid}; ignored.")
                continue
            earliest = max(row.eta_day, row.ls_day, 1)
            latest = row.le_day + int(row.laycan_flex_days)
            is_open = lambda d: (b, d) in m["open"] and (b, d) not in closed
            if not kf.get("date") and b == row.planned_berth:
                kf = dict(kf, date=_date(row.planned_day, d1))     # "keep on its berth" = keep its planned slot
                notes.append(f"No date given: using {cid}'s planned slot {b} {kf['date']}.")
            if kf.get("date"):
                d = _day(kf["date"], d1)
                problems = []
                if not is_open(d):
                    problems.append(f"{b} is closed on {_date(d, d1)}")
                if d < earliest:
                    problems.append(f"the ship cannot load before {_date(earliest, d1)} (ETA/laycan start)")
                if not problems:
                    if d > latest:
                        c.loc[i, "laycan_flex_days"] = d - row.le_day
                        notes.append(f"{cid} kept on {b} {_date(d, d1)}, after its laycan + flex ({_date(latest, d1)}): waiting/demurrage applies.")
                    else:
                        notes.append(f"{cid} kept on {b} {_date(d, d1)} as requested.")
                    fixed[cid] = (b, d)
                    continue
                notes.append(f"Requested '{cid} on {b} on {_date(d, d1)}' is infeasible: " + "; ".join(problems) + ".")
            # earliest open day on that berth from the ship's earliest possible day
            d = next((x for x in range(earliest, H + 1) if is_open(x) and x >= earliest), None)
            if d is None:
                notes.append(f"{b} has no open day for {cid} within the horizon; {cid} left to the optimiser.")
                continue
            if d > latest:
                c.loc[i, "laycan_flex_days"] = d - row.le_day
                notes.append(f"Nearest feasible: keep {cid} on {b} on {_date(d, d1)} (first open day), which is after its "
                             f"laycan + flex ({_date(latest, d1)}): the ship waits {d - earliest} day(s) and demurrage applies.")
            else:
                notes.append(f"Nearest feasible: keep {cid} on {b} on {_date(d, d1)}.")
            fixed[cid] = (b, d)

        plan_after = co.simulate(m)
        base_m, _ = _load()
        base_plan, _ = co.optimise(base_m)
        new_plan, _ = co.optimise(m, fixed=fixed, closed=closed)
        what_if = _plan_metrics(m, new_plan, plan_after, d1, "what-if")
        pub = base_plan.set_index("cargo_id")
        diffs = []
        for r in new_plan.itertuples():
            pb, pd_ = pub.loc[r.cargo_id, "berth_id"], pub.loc[r.cargo_id, "load_day"]
            if (r.berth_id, r.load_day) != (pb, pd_):
                ch = next((x for x in what_if["changed_cargoes_vs_original_plan"] if x["cargo_id"] == r.cargo_id), {})
                diffs.append({"cargo_id": r.cargo_id,
                              "published_plan": f"{pb} {_date(pd_, d1) if pd_ == pd_ and pd_ is not None else 'deferred'}",
                              "what_if": f"{r.berth_id} {_date(r.load_day, d1) if r.load_day == r.load_day and r.load_day is not None else 'deferred'}",
                              "waiting_days": ch.get("waiting_days", 0), "demurrage_usd": ch.get("demurrage_usd", 0)})
        result = {"differences_vs_published_optimised_plan": diffs,
                  "scenario": "after (Ruwais LPG Berth 2 closed 2026-12-07 to 2026-12-10)",
                  "horizon": f"{_date(1, d1)} to {_date(H, d1)}",
                  "overrides_applied": {"keep_fixed": {k: [v[0], _date(v[1], d1)] for k, v in fixed.items()},
                                        "close_berths": [[b, _date(d, d1)] for b, d in sorted(closed)]},
                  "feasibility_notes": notes,
                  "what_if_plan": what_if,
                  "published_optimised_plan": {k: v for k, v in _plan_metrics(base_m, base_plan, co.simulate(base_m), d1, "optimised").items()
                                               if k != "changed_cargoes_vs_original_plan"},
                  "source": "cargo_optimizer (SciPy MILP) on cargo_risk, berths, berth_calendar, tanks, buyer_contracts; "
                            "advisory what-if only, nothing saved."}
        return result
