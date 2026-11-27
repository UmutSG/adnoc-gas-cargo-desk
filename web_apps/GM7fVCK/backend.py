# ADNOC Gas - Cargo Schedule Risk Desk - backend (DSS injects `app`; do not create Flask app).
# Read-only: selects and shapes governed columns. Scoring only via the deployed API or the saved model.
import json
import math
import threading

import dataiku
import pandas as pd
from flask import jsonify, request

PROJECT_NOTE = "ADNOCGAS_CARGODESK"
MODEL_ID = "u6C5ATKj"
API_URLS = [
    "https://api-0695c1a1-a3e468a0-int2.gis-dataiker-2.getitstarted.dataiku.com/public/api/v1/cargo_delay_risk",
    "https://api-node-0695c1a1-0.api-h-node-0695c1a1.space-a3e468a0-int2.svc.cluster.local:12000/public/api/v1/cargo_delay_risk",
    "https://api-node-0695c1a1-1.api-h-node-0695c1a1.space-a3e468a0-int2.svc.cluster.local:12000/public/api/v1/cargo_delay_risk",
]
API_ENDPOINT = "predict_delay"
API_KEY_SECRET = "cargo_delay_api_key"   # user secret (Profile > Credentials > Other credentials); never hard-code the key


def _api_key():
    try:
        info = dataiku.api_client().get_auth_info(with_secrets=True)
        for sec in info.get("secrets", []):
            if sec.get("key") == API_KEY_SECRET:
                return (sec.get("value") or "").strip() or None
    except Exception:
        pass
    return None
FEATURES = ["eta_vs_laycan_hours", "wind_forecast_kn", "berth_open", "product_berths_open",
            "vessel_age_years", "product", "laycan_month"]

_LOCK = threading.Lock()
_CACHE = {}
_PREDICTOR = {}


def _df(name):
    with _LOCK:
        if name not in _CACHE:
            _CACHE[name] = dataiku.Dataset(name).get_dataframe()
        return _CACHE[name]


def _clean(v):
    try:
        import numpy as np
        if isinstance(v, np.generic):
            v = v.item()
    except Exception:
        pass
    if v is None:
        return ""
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float):
        if math.isnan(v):
            return ""
        return int(v) if v.is_integer() else round(v, 4)
    return v


def _rows(df):
    return [{k: _clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]


def _d(v):
    return str(v)[:10] if v not in (None, "") else ""


def _build():
    plan = _df("optimised_plan")
    tank = _df("tank_projection")
    cal = _df("berth_calendar")
    berths = _rows(_df("berths"))
    risk = _df("cargo_risk")
    notes = {r["cargo_id"]: r for r in _rows(_df("notice_drafts"))}

    risk_by = {(r["scenario"], r["cargo_id"]): r for r in _rows(risk)}
    views = {}
    for view, scen, tscen, pre in (("before", "before", "before", "donothing"),
                                   ("after", "after", "after", "donothing"),
                                   ("optimised", "after", "optimised", "optimised")):
        rows = _rows(plan[plan["scenario"] == scen])
        cargoes = []
        for r in rows:
            rk = risk_by.get((scen, r["cargo_id"]), {})
            if view == "before":
                nb, nd = r["planned_berth"], r["planned_date"]
            else:
                nb, nd = r[pre + "_berth"], r[pre + "_date"]
            changed = bool(r["changed"]) if view == "optimised" else False
            at_risk = bool(r["at_risk"])
            if view == "optimised":
                status = "Moved" if changed else ("Monitor" if at_risk else "On plan")
                dem = r["optimised_demurrage_usd"]
            else:
                status = "At risk" if at_risk else "On plan"
                dem = r["donothing_demurrage_usd"]
            try:
                expl = json.loads(rk.get("explanations") or "{}")
            except Exception:
                expl = {}
            nt = notes.get(r["cargo_id"]) if view == "optimised" else None
            cargoes.append({
                "cargo_id": r["cargo_id"], "product": r["product"], "site": r["site"],
                "buyer": r["buyer_name"], "country": r["country"], "contract_type": r["contract_type"],
                "vessel": r["vessel_name"], "vessel_type": r["vessel_type"], "quantity_t": r["quantity_t"],
                "laycan_start": _d(r["laycan_start"]), "laycan_end": _d(r["laycan_end"]),
                "planned_berth": r["planned_berth"], "planned_date": _d(r["planned_date"]),
                "new_berth": nb, "new_date": _d(nd),
                "delay_risk": r["delay_risk"], "at_risk": at_risk, "changed": changed, "status": status,
                "demurrage_usd": dem, "change_reason": r["change_reason"] if view == "optimised" else "",
                "notice_hours": r["notice_hours"], "laycan_flex_days": r["laycan_flex_days"],
                "demurrage_usd_per_day": r["demurrage_usd_per_day"],
                "explanations": expl,
                "features": {k: rk.get(k) for k in FEATURES},
                "eta": _d(r["eta"]),
                "notice": ({"subject": nt["notice_subject"], "body": nt["notice_body"]} if nt else None),
            })
        cargoes.sort(key=lambda c: -float(c["delay_risk"] or 0))

        t = tank[tank["scenario"] == tscen].sort_values(["product", "day"])
        tanks = {}
        for p, g in t.groupby("product"):
            tanks[p] = _rows(g[["day", "date", "fill_pct", "alarm_pct", "above_alarm", "level_t", "capacity_t"]])
        lpg = tanks.get("LPG", [])
        peak = max(lpg, key=lambda x: x["fill_pct"]) if lpg else None
        first_alarm = next((x for x in lpg if x["above_alarm"]), None)

        c = cal[cal["scenario"] == scen]
        crows = _rows(c)
        first_day = min(x["date"] for x in crows)
        open_first = [x for x in crows if x["date"] == first_day and x["berth_status"] == "Open"]
        closed = [x for x in crows if x["berth_status"] != "Open"]

        kpis = {
            "at_risk": sum(1 for x in cargoes if x["at_risk"] and not x["changed"]),
            "flagged": sum(1 for x in cargoes if x["at_risk"]),
            "lpg_peak": peak["fill_pct"] if peak else None,
            "lpg_peak_date": peak["date"] if peak else "",
            "lpg_alarm_date": first_alarm["date"] if first_alarm else "",
            "lpg_alarm_pct": lpg[0]["alarm_pct"] if lpg else 95,
            "berths_open": len(open_first), "berths_total": len(berths), "first_day": first_day,
            "berth_days_open": len(crows) - len(closed), "berth_days_total": len(crows),
            "demurrage": sum(float(x["demurrage_usd"] or 0) for x in cargoes),
            "changes": sum(1 for x in cargoes if x["changed"]),
        }
        views[view] = {"kpis": kpis, "cargoes": cargoes, "tanks": tanks,
                       "closed": [{"berth_id": x["berth_id"], "date": x["date"], "reason": x["reason"]} for x in closed]}
    return {"views": views, "berths": berths, "horizon_start": min(x["date"] for x in _rows(cal))}


@app.route("/api/data")  # noqa: F821
def api_data():
    try:
        with _LOCK:
            data = _CACHE.get("__payload")
        if data is None:
            data = _build()
            with _LOCK:
                _CACHE["__payload"] = data
        return jsonify(data)
    except Exception as exc:
        import traceback
        return jsonify({"error": str(exc), "trace": traceback.format_exc()[-800:]}), 500


@app.route("/api/reload")  # noqa: F821
def api_reload():
    with _LOCK:
        _CACHE.clear()
    return jsonify({"ok": True})


def _score_api(feats):
    import requests
    last = None
    for base in API_URLS:
        try:
            key = _api_key()
            import logging
            logging.warning("Calling %s (API key found: %s, length %s)", base.split("/public")[0], bool(key), len(key) if key else 0)
            r = requests.post(base + "/" + API_ENDPOINT + "/predict", json={"features": feats},
                              headers={"Authorization": "Bearer " + key} if key else {}, timeout=4, verify=False)
            if r.status_code == 200:
                res = r.json().get("result", {})
                probas = res.get("probas", {})
                p1 = probas.get("1", probas.get(1))
                if p1 is None and "proba_1" in res:
                    p1 = res["proba_1"]
                if p1 is not None:
                    return float(p1)
            last = "HTTP %s %s" % (r.status_code, r.text[:120])
        except Exception as exc:
            last = str(exc)[:120]
    raise RuntimeError("API unreachable (key length %s): %s" % (len(_api_key() or ""), last))


def _score_local(feats):
    if "p" not in _PREDICTOR:
        _PREDICTOR["p"] = dataiku.Model(MODEL_ID).get_predictor()
    df = pd.DataFrame([feats])
    pred = _PREDICTOR["p"]
    try:
        out = pred.predict(df, with_probas=True)
    except TypeError:
        out = pred.predict(df)
    if hasattr(out, "columns"):
        for col in ("proba_1", "1"):
            if col in out.columns:
                return float(out[col].iloc[0])
    p = _PREDICTOR["p"]
    if hasattr(p, "predict_proba"):
        pr = p.predict_proba(df)
        return float(pr[0][1])
    raise RuntimeError("Predictor returned no probability: %r" % (out,))


@app.route("/api/score", methods=["POST"])  # noqa: F821
def api_score():
    body = request.get_json(force=True, silent=True) or {}
    feats = {
        "eta_vs_laycan_hours": float(body.get("eta_vs_laycan_hours", 0)),
        "wind_forecast_kn": float(body.get("wind_forecast_kn", 0)),
        "berth_open": int(body.get("berth_open", 1)),
        "product_berths_open": int(body.get("product_berths_open", 1)),
        "vessel_age_years": float(body.get("vessel_age_years", 0)),
        "product": str(body.get("product", "LPG")),
        "laycan_month": int(body.get("laycan_month", 12)),
    }
    try:
        return jsonify({"probability": _score_api(feats), "path": "Scored by API endpoint"})
    except Exception as api_exc:
        import logging
        logging.warning("API endpoint scoring failed, falling back to in-Dataiku scoring: %s", api_exc)
        try:
            prob = _score_local(feats)
            logging.warning("API_FALLBACK_REASON: %s", api_exc)
            return jsonify({"probability": prob, "path": "Scored in Dataiku",
                            "note": str(api_exc)[:160]})
        except Exception as exc:
            return jsonify({"error": "Scoring failed: %s" % exc, "api": str(api_exc)[:160]}), 500
