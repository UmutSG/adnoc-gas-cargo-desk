# Re-plan berths and days for the 14-day horizon after the disruption (SciPy MILP, project library cargo_optimizer).
# Inputs: cargo_risk (delay-model scores, both scenarios), berths, berth_calendar, tanks, buyer_contracts.
# Outputs: optimised_plan (one row per cargo and scenario), plan_changes (changed cargoes only), tank_projection.
from datetime import date, timedelta

import dataiku
import pandas as pd

import cargo_optimizer as co

v = dataiku.get_custom_variables()
D1 = date.fromisoformat(v.get("horizon_start", "2026-12-07"))
THR = float(v.get("risk_threshold", "0.55"))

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
risk["at_risk"] = risk["delay_risk"] >= THR


def model(sc):
    c = risk[risk.scenario == sc].drop(columns=["laycan_flex_days", "demurrage_usd_per_day"], errors="ignore")
    return co.prepare(c, berths, calendar[calendar.scenario == sc], tanks, buyers, D1)


mB, mA = model("before"), model("after")
plan_before = co.simulate(mB)
plan_after = co.simulate(mA)
plan_opt, objective = co.optimise(mA)
cmp_after = co.compare(mA, plan_before, plan_after, plan_opt)
cmp_before = co.compare(mB, plan_before, plan_before, plan_before)
closed = calendar[(calendar.scenario == "after") & (calendar.berth_status == "Closed")]


def reason(row, r):
    if not row["changed"]:
        return ""
    parts = []
    if ((closed.berth_id == row["planned_berth"]) & (closed.date == row["planned_date"])).any():
        parts.append(f"{row['planned_berth']} closed on {row['planned_date']}")
    if r["eta"] > row["planned_date"]:
        parts.append(f"ship ETA {r['eta']} is after the planned date")
    if not parts:
        parts.append("frees berth/tank capacity for disrupted cargoes")
    move = f"{row['planned_berth']} {row['planned_date']} -> {row['optimised_berth']} {row['optimised_date']}"
    return "; ".join(parts) + f" ({move})"


keep = ["cargo_id", "product", "site", "buyer_id", "buyer_name", "country", "contract_type", "notice_hours", "vessel_name",
        "vessel_type", "quantity_t", "laycan_start", "laycan_end", "eta", "wind_forecast_kn", "delay_risk", "at_risk"]
rows = []
for sc, cmp in (("before", cmp_before), ("after", cmp_after)):
    info = risk[risk.scenario == sc].set_index("cargo_id")
    for _, row in cmp.iterrows():
        r = info.loc[row["cargo_id"]]
        d = {k: r[k] for k in keep if k != "cargo_id"}
        d.update(row.to_dict())
        d["scenario"] = sc
        d["change_reason"] = reason(row, r) if sc == "after" else ""
        rows.append(d)
plan = pd.DataFrame(rows)
cols = ["scenario", "cargo_id"] + [c for c in plan.columns if c not in ("scenario", "cargo_id")]
plan = plan[cols]
plan["laycan_flex_days"] = plan["buyer_id"].map(buyers.set_index("buyer_id")["laycan_flex_days"])

changes = plan[(plan.scenario == "after") & (plan.changed)].drop(columns=["scenario"]).reset_index(drop=True)

proj = pd.concat([co.project(mB, plan_before, "before"), co.project(mA, plan_after, "after"),
                  co.project(mA, plan_opt, "optimised")], ignore_index=True)

dataiku.Dataset("optimised_plan").write_with_schema(plan)
dataiku.Dataset("plan_changes").write_with_schema(changes)
dataiku.Dataset("tank_projection").write_with_schema(proj)
