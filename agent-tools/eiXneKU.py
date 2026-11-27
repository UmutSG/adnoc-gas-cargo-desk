# tank_projection_lookup: daily tank levels from dataset tank_projection, with peak / alarm summary per scenario and product.
import json

import dataiku
from dataiku.llm.agent_tools import BaseAgentTool


class TankProjectionLookup(BaseAgentTool):
    def set_config(self, config, plugin_config):
        self.config = config

    def get_descriptor(self, tool):
        return {
            "description": (
                "Daily projected tank levels (14 days from 2026-12-07) from dataset tank_projection. Scenarios: 'before' "
                "(no disruption), 'after' (do nothing after the Ruwais LPG Berth 2 closure), 'optimised' (published "
                "optimised plan). Products: LPG (Ruwais), LNG (Das), Sulphur (Ruwais). Returns a summary per scenario and "
                "product (peak fill %, peak date, first alarm date, days above the 95 % high-level alarm) and the daily rows "
                "(date, day, level_t, capacity_t, fill_pct, above_alarm). Use for 'when does the tank hit alarm', "
                "'peak fill', 'tank impact'. Leave filters empty to get all scenarios/products."),
            "inputSchema": {
                "$id": "https://dataiku.com/agents/tools/tank-projection-lookup/input",
                "type": "object",
                "properties": {
                    "scenario": {"type": "string", "enum": ["before", "after", "optimised"]},
                    "product": {"type": "string", "enum": ["LPG", "LNG", "Sulphur"]},
                    "include_daily_rows": {"type": "boolean", "description": "Default true"}},
            },
        }

    def load_sample_query(self, tool):
        return {"input": {"product": "LPG"}}

    def invoke(self, input, trace):
        args = input.get("input", {}) or {}
        df = dataiku.Dataset("tank_projection").get_dataframe()
        if args.get("scenario"):
            df = df[df.scenario == args["scenario"]]
        if args.get("product"):
            df = df[df["product"].str.lower() == str(args["product"]).lower()]
        summary = []
        for (sc, p), g in df.groupby(["scenario", "product"]):
            g = g.sort_values("day")
            top = g.sort_values(["fill_pct", "day"], ascending=[False, True]).iloc[0]
            alarm = g[g.above_alarm.astype(str).str.lower() == "true"]
            summary.append({"scenario": sc, "product": p, "peak_fill_pct": float(top.fill_pct),
                            "peak_date": str(top.date)[:10], "peak_day": int(top.day),
                            "alarm_pct": float(g.alarm_pct.iloc[0]),
                            "first_alarm_date": str(alarm.date.iloc[0])[:10] if len(alarm) else None,
                            "first_alarm_day": int(alarm.day.iloc[0]) if len(alarm) else None,
                            "days_above_alarm": int(len(alarm))})
        out = {"source": "dataset tank_projection (synthetic, horizon 2026-12-07 to 2026-12-20)", "summary": summary}
        if args.get("include_daily_rows", True):
            cols = ["scenario", "product", "day", "date", "level_t", "capacity_t", "fill_pct", "above_alarm"]
            out["daily_rows"] = df[cols].astype(str).to_dict(orient="records")
        trace.attributes["rows"] = len(df)
        return {"output": json.dumps(out)}
