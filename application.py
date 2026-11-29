"""
FireCast - Algerian Forest Fire FWI Predictor (Flask)

Local run :  python application.py
Production:  gunicorn application:application   (AWS EB / EC2 / Docker)
NOTE: the Flask object is named `application` because AWS Elastic Beanstalk
looks for exactly that name in application.py.
"""
import io
import os
import re
import json
import pickle
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template, request, send_file, Response

warnings.filterwarnings("ignore")

BASE = Path(__file__).resolve().parent
SCALER_PATH = BASE / "models" / "sc.pkl"
MODEL_PATH = BASE / "data" / "ridge.pkl"
DATA_PATH = BASE / "data" / "Algerian_forest_fires_cleand _dataset.csv"

application = Flask(__name__)
application.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit
app = application  # alias for local dev

# Must match the column order used when the scaler was fitted
FEATURES = ["Temperature", "RH", "Ws", "Rain", "FFMC", "DMC", "ISI", "Classes", "Region"]

# name: (min, max, default, step, unit, help)
RANGES = {
    "Temperature": (15, 50, 32, 1, "°C", "Noon temperature"),
    "RH": (10, 100, 62, 1, "%", "Relative humidity"),
    "Ws": (0, 40, 15, 1, "km/h", "Wind speed"),
    "Rain": (0, 20, 0, 0.1, "mm", "Rainfall in last 24h"),
    "FFMC": (20, 100, 78, 0.1, "", "Fine Fuel Moisture Code - dryness of surface litter"),
    "DMC": (0, 70, 15, 0.1, "", "Duff Moisture Code - medium-depth organic layer"),
    "ISI": (0, 25, 4.7, 0.1, "", "Initial Spread Index - how fast fire can spread"),
}

PRESETS = {
    "Calm & wet day": dict(Temperature=24, RH=88, Ws=8, Rain=8.0, FFMC=45, DMC=3, ISI=0.5, Classes=0, Region=0),
    "Normal summer day": dict(Temperature=32, RH=62, Ws=15, Rain=0.0, FFMC=78, DMC=15, ISI=4.7, Classes=0, Region=0),
    "Hot & dry day": dict(Temperature=38, RH=30, Ws=22, Rain=0.0, FFMC=92, DMC=45, ISI=13, Classes=1, Region=1),
    "Extreme danger": dict(Temperature=42, RH=22, Ws=28, Rain=0.0, FFMC=96, DMC=65, ISI=19, Classes=1, Region=1),
}

LEVELS = [  # (upper bound, name, colour, advice)
    (5, "LOW", "#2e9e5b",
     ["Normal activity is fine.", "Campfires allowed with basic care.", "Keep monitoring weather trends."]),
    (10, "MODERATE", "#d4a90f",
     ["Be careful with open flames.", "Clear dry grass around camps.", "Keep water nearby."]),
    (20, "HIGH", "#f08a24",
     ["Avoid open fires and burning waste.", "Increase patrols in forest areas.", "Alert nearby villages / fire stations."]),
    (1e9, "EXTREME", "#d6322b",
     ["Ban all outdoor fires immediately.", "Pre-position fire-fighting teams.", "Prepare an evacuation plan for nearby areas."]),
]

REGION_NAMES = {0: "Bejaia", 1: "Sidi-Bel Abbes"}


# ------------------------------------------------------------ model / data
_cache = {}


def load_models():
    if "models" not in _cache:
        with open(SCALER_PATH, "rb") as f:
            sc = pickle.load(f)
        with open(MODEL_PATH, "rb") as f:
            model = pickle.load(f)
        _cache["models"] = (sc, model)
    return _cache["models"]


def load_dataset():
    if "df" not in _cache:
        if not DATA_PATH.exists():
            _cache["df"] = None
        else:
            df = pd.read_csv(DATA_PATH)
            df["Classes"] = np.where(df["Classes"].str.contains("not fire"), 0, 1)
            _cache["df"] = df
    return _cache["df"]


def clean_inputs(data: dict) -> dict:
    """Validate + clamp inputs coming from the browser."""
    out = {}
    for k in FEATURES:
        if k not in data:
            raise ValueError(f"Missing value: {k}")
        try:
            v = float(data[k])
        except (TypeError, ValueError):
            raise ValueError(f"{k} must be a number")
        if not np.isfinite(v):
            raise ValueError(f"{k} must be a finite number")
        if k in RANGES:
            lo, hi = RANGES[k][0], RANGES[k][1]
            v = min(max(v, lo), hi)
        else:
            v = 1 if v >= 0.5 else 0
        out[k] = v
    return out


def predict_fwi(inputs: dict) -> float:
    sc, model = load_models()
    X = pd.DataFrame([[inputs[f] for f in FEATURES]], columns=FEATURES)
    return float(max(0.0, model.predict(sc.transform(X))[0]))


def predict_df(df: pd.DataFrame) -> np.ndarray:
    sc, model = load_models()
    return np.clip(model.predict(sc.transform(df[FEATURES])), 0, None)


def risk_level(fwi: float):
    for ub, name, colour, advice in LEVELS:
        if fwi < ub:
            return name, colour, advice
    return LEVELS[-1][1:]


def contributions(inputs: dict):
    """Ridge is linear, so each feature's contribution is exact: z * coef."""
    sc, model = load_models()
    X = pd.DataFrame([[inputs[f] for f in FEATURES]], columns=FEATURES)
    z = sc.transform(X)[0]
    contrib = z * model.coef_
    return [{"feature": f, "impact": round(float(c), 3)} for f, c in zip(FEATURES, contrib)]


def full_result(inputs: dict) -> dict:
    fwi = predict_fwi(inputs)
    level, colour, advice = risk_level(fwi)
    return {"fwi": round(fwi, 2), "level": level, "colour": colour,
            "advice": advice, "contributions": contributions(inputs)}


def build_report(inputs: dict, res: dict) -> str:
    lines = ["ALGERIAN FOREST FIRE - FWI PREDICTION REPORT", "=" * 46,
             f"Generated : {datetime.now():%Y-%m-%d %H:%M:%S}", "", "INPUTS", "-" * 46]
    for k in FEATURES:
        v = inputs[k]
        if k == "Classes":
            v = "Fire" if v == 1 else "Not fire"
        elif k == "Region":
            v = REGION_NAMES[int(v)]
        lines.append(f"{k:<14}: {v}")
    lines += ["", "RESULT", "-" * 46, f"Predicted FWI : {res['fwi']:.2f}",
              f"Risk level    : {res['level']}", "", "RECOMMENDED ACTIONS", "-" * 46]
    lines += [f"- {a}" for a in res["advice"]]
    return "\n".join(lines)


# ----------------------------------------------------------------- chatbot
KNOWLEDGE = {
    "fwi": "**FWI (Fire Weather Index)** tells how intense a fire could be if one starts. Higher = more dangerous. Roughly: <5 low, 5-10 moderate, 10-20 high, >20 extreme.",
    "ffmc": "**FFMC** (Fine Fuel Moisture Code) shows how dry surface leaves/twigs are. Above ~85 fires ignite very easily.",
    "dmc": "**DMC** (Duff Moisture Code) tracks moisture in the medium-depth organic layer. High DMC = fires burn deeper and longer.",
    "isi": "**ISI** (Initial Spread Index) combines wind and FFMC to show how fast a fire would spread.",
    "dc": "**DC** (Drought Code) shows deep, long-term dryness. (Not used by this model.)",
    "bui": "**BUI** (Buildup Index) combines DMC and DC. (Dropped in this project because of high correlation.)",
    "rh": "**RH** is relative humidity. Lower humidity = drier fuel = higher fire risk.",
    "rain": "**Rain** in the last 24h. Even >1 mm reduces fire risk noticeably.",
    "ws": "**Ws** is wind speed (km/h). Strong wind spreads fire faster.",
    "region": "The dataset has 2 regions: **0 = Bejaia** (north-east) and **1 = Sidi-Bel Abbes** (north-west) of Algeria.",
    "model": "The app uses a **Ridge Regression** model trained on 243 days of Algerian forest data (Jun-Sep 2012). Inputs are standardised with StandardScaler first.",
    "dataset": "Dataset: Algerian Forest Fires (2012), 243 rows, two regions, weather + fire-index columns.",
    "download": "Use the **Download** buttons under the result, or the **History** tab for CSV / JSON / Excel.",
    "batch": "Open the **Batch** tab and upload a CSV with columns: " + ", ".join(FEATURES) + ".",
}

NUM_PATTERNS = {
    "Temperature": r"\b(?:temp(?:erature)?)\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "RH": r"\b(?:rh|humidity)\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "Ws": r"\b(?:ws|wind(?:\s*speed)?)\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "Rain": r"\b(?:rain(?:fall)?)\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "FFMC": r"\bffmc\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "DMC": r"\bdmc\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
    "ISI": r"\bisi\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)",
}


def chatbot_reply(msg: str, current: dict) -> dict:
    """Returns {"reply": markdown-ish text, "apply": optional inputs dict}."""
    m = msg.lower().strip()

    if re.search(r"\b(hi|hello|hey|namaste|hii)\b", m) and len(m) < 25:
        return {"reply": "Namaste! 👋 Main **FireBot** hoon. Aap puch sakte ho:\n"
                         "- *What is FFMC?*\n- *predict temp 38 rh 30 wind 20 ffmc 92 dmc 40 isi 12*\n"
                         "- *explain my result*\n- *how to reduce fire risk?*"}

    if any(w in m for w in ["predict", "calculate", "what if", "what-if", "check"]) and re.search(r"\d", m):
        vals, found = dict(current), []
        for k, pat in NUM_PATTERNS.items():
            hit = re.search(pat, m)
            if hit:
                vals[k] = float(hit.group(1))
                found.append(k)
        if "sidi" in m:
            vals["Region"] = 1
        if "bejaia" in m:
            vals["Region"] = 0
        if "not fire" in m or "no fire" in m:
            vals["Classes"] = 0
        elif "with fire" in m or "fire observed" in m or "fire yes" in m:
            vals["Classes"] = 1
        if not found:
            return {"reply": "Mujhe koi value nahi mili. Try: *predict temp 35 rh 40 wind 18 ffmc 88 dmc 30 isi 9*"}
        vals = clean_inputs(vals)
        res = full_result(vals)
        txt = ("I used: " + ", ".join(f"**{k}={vals[k]:g}**" for k in found) +
               " (others from your sliders).\n\n"
               f"### FWI = {res['fwi']:.2f} → {res['level']}\n" +
               "\n".join(f"- {a}" for a in res["advice"]) +
               "\n\nClick **Apply to sliders** below to load these values.")
        return {"reply": txt, "apply": vals}

    if any(w in m for w in ["my result", "current", "explain", "result", "why"]):
        res = full_result(current)
        c = sorted(res["contributions"], key=lambda x: x["impact"], reverse=True)
        return {"reply": f"Current FWI is **{res['fwi']:.2f}** ({res['level']}).\n\n"
                         f"- Biggest factor **raising** it: **{c[0]['feature']}**\n"
                         f"- Biggest factor **lowering** it: **{c[-1]['feature']}**\n\n"
                         "Change the sliders - the gauge updates instantly."}

    if any(w in m for w in ["reduce", "prevent", "safe", "tips", "advice", "kya karu", "bachao"]):
        return {"reply": "**Ways to reduce fire risk:**\n- Avoid open flames on dry/windy days\n"
                         "- Clear dry leaves & brush near settlements\n- Don't throw cigarettes in forests\n"
                         "- Report smoke early\n- Maintain fire breaks\n\n"
                         "Sliders mein Rain/Humidity badha ke dekho - risk kitna girta hai!"}

    df = load_dataset()
    if df is not None and any(w in m for w in ["highest", "worst", "max"]):
        r = df.loc[df["FWI"].idxmax()]
        return {"reply": f"Highest FWI in dataset: **{r.FWI}** on {int(r.day)}/{int(r.month)}/{int(r.year)} "
                         f"(Temp {r.Temperature:g}°C, RH {r.RH:g}%, Wind {r.Ws:g} km/h)."}
    if df is not None and any(w in m for w in ["average", "mean"]):
        return {"reply": f"Average FWI in dataset is **{df['FWI'].mean():.2f}** across {len(df)} days."}

    for key, ans in KNOWLEDGE.items():
        if re.search(rf"\b{key}\b", m):
            return {"reply": ans}
    if "fire weather" in m:
        return {"reply": KNOWLEDGE["fwi"]}

    return {"reply": "Samajh nahi aaya 🤔. Try:\n- *what is ffmc*\n"
                     "- *predict temp 36 rh 35 wind 20 ffmc 90 dmc 35 isi 10*\n- *explain my result*\n- *how to download*"}


# ------------------------------------------------------------------ routes
@application.route("/")
def index():
    return render_template("index.html", ranges=RANGES, presets=PRESETS, features=FEATURES)


@application.route("/health")
def health():
    """Health-check endpoint for AWS load balancers."""
    try:
        load_models()
        return jsonify(status="ok")
    except Exception as e:  # pragma: no cover
        return jsonify(status="error", detail=str(e)), 500


@application.route("/api/predict", methods=["POST"])
def api_predict():
    try:
        return jsonify(full_result(clean_inputs(request.get_json(force=True, silent=True) or {})))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@application.route("/api/whatif", methods=["POST"])
def api_whatif():
    body = request.get_json(force=True, silent=True) or {}
    feat = body.get("feature")
    if feat not in RANGES:
        return jsonify(error="Unknown feature"), 400
    try:
        base = clean_inputs(body.get("inputs", {}))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    lo, hi = RANGES[feat][0], RANGES[feat][1]
    xs = np.linspace(lo, hi, 60)
    sc, model = load_models()
    df = pd.DataFrame([{**base, feat: float(x)} for x in xs])[FEATURES]
    ys = np.clip(model.predict(sc.transform(df)), 0, None)
    return jsonify(xs=[round(float(x), 2) for x in xs], ys=[round(float(y), 2) for y in ys],
                   current_x=base[feat], current_y=round(predict_fwi(base), 2), unit=RANGES[feat][4])


@application.route("/api/compare", methods=["POST"])
def api_compare():
    body = request.get_json(force=True, silent=True) or {}
    out = {}
    for key in ("a", "b"):
        name = body.get(key)
        if name not in PRESETS:
            return jsonify(error="Unknown scenario"), 400
        r = full_result(PRESETS[name])
        out[key] = {"name": name, "fwi": r["fwi"], "level": r["level"], "colour": r["colour"]}
    return jsonify(out)


@application.route("/api/random")
def api_random():
    df = load_dataset()
    if df is None:
        return jsonify(error="Dataset not found"), 404
    r = df.sample(1).iloc[0]
    return jsonify({k: float(r[k]) for k in FEATURES})


@application.route("/api/chat", methods=["POST"])
def api_chat():
    body = request.get_json(force=True, silent=True) or {}
    msg = str(body.get("message", ""))[:500]
    if not msg.strip():
        return jsonify(error="Empty message"), 400
    try:
        current = clean_inputs(body.get("inputs", {}))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return jsonify(chatbot_reply(msg, current))


@application.route("/api/data")
def api_data():
    df = load_dataset()
    if df is None:
        return jsonify(error="Dataset not found"), 404
    feat = request.args.get("feature", "Temperature")
    if feat not in RANGES:
        feat = "Temperature"
    cols = list(RANGES) + ["FWI"]
    corr = df[cols].corr().round(2)
    monthly = df.groupby("month")["FWI"].mean().round(2)
    names = {6: "Jun", 7: "Jul", 8: "Aug", 9: "Sep"}
    return jsonify(
        scatter=[{"x": float(a), "y": float(b), "fire": int(c)} for a, b, c in zip(df[feat], df["FWI"], df["Classes"])],
        corr={"cols": cols, "values": corr.values.tolist()},
        monthly={"labels": [names.get(int(i), str(i)) for i in monthly.index], "values": monthly.tolist()},
        stats={"rows": int(len(df)), "avg": round(float(df["FWI"].mean()), 2), "max": float(df["FWI"].max()),
               "fire_days": int(df["Classes"].sum())})


@application.route("/api/batch", methods=["POST"])
def api_batch():
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith(".csv"):
        return jsonify(error="Please upload a .csv file"), 400
    try:
        raw = pd.read_csv(f)
        if "Classes" in raw and raw["Classes"].dtype == object:
            raw["Classes"] = np.where(raw["Classes"].str.contains("not fire", case=False), 0, 1)
        missing = [c for c in FEATURES if c not in raw.columns]
        if missing:
            return jsonify(error="Missing columns: " + ", ".join(missing)), 400
        if len(raw) > 5000:
            return jsonify(error="Max 5000 rows allowed"), 400
        raw = raw.dropna(subset=FEATURES).copy()
        raw["Predicted_FWI"] = predict_df(raw).round(2)
        raw["Risk"] = raw["Predicted_FWI"].apply(lambda v: risk_level(v)[0])
    except Exception as e:
        return jsonify(error=f"Could not process file: {e}"), 400

    if request.form.get("download") == "1":
        return Response(raw.to_csv(index=False), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=batch_predictions.csv"})
    counts = raw["Risk"].value_counts().to_dict()
    return jsonify(rows=raw.head(200).to_dict(orient="records"), total=int(len(raw)),
                   avg=round(float(raw["Predicted_FWI"].mean()), 2), counts=counts,
                   columns=list(raw.columns), fwi=raw["Predicted_FWI"].tolist())


@application.route("/api/template.csv")
def api_template():
    df = pd.DataFrame(list(PRESETS.values()))[FEATURES]
    return Response(df.to_csv(index=False), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=template.csv"})


@application.route("/api/download/report", methods=["POST"])
def dl_report():
    try:
        inputs = clean_inputs(request.get_json(force=True, silent=True) or {})
    except ValueError as e:
        return jsonify(error=str(e)), 400
    txt = build_report(inputs, full_result(inputs))
    return Response(txt, mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=fwi_report.txt"})


@application.route("/api/download/result", methods=["POST"])
def dl_result():
    try:
        inputs = clean_inputs(request.get_json(force=True, silent=True) or {})
    except ValueError as e:
        return jsonify(error=str(e)), 400
    r = full_result(inputs)
    df = pd.DataFrame([{**inputs, "FWI": r["fwi"], "Risk": r["level"]}])
    return Response(df.to_csv(index=False), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=fwi_prediction.csv"})


@application.route("/api/download/history/<fmt>", methods=["POST"])
def dl_history(fmt):
    rows = request.get_json(force=True, silent=True) or []
    if not isinstance(rows, list) or not rows:
        return jsonify(error="History is empty"), 400
    df = pd.DataFrame(rows)
    if fmt == "csv":
        return Response(df.to_csv(index=False), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=fwi_history.csv"})
    if fmt == "json":
        return Response(df.to_json(orient="records", indent=2), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=fwi_history.json"})
    if fmt == "xlsx":
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as w:
            df.to_excel(w, index=False, sheet_name="Predictions")
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="fwi_history.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    return jsonify(error="Unknown format"), 400


@application.route("/api/download/chat", methods=["POST"])
def dl_chat():
    msgs = request.get_json(force=True, silent=True) or []
    txt = "\n\n".join(f"{str(m.get('role', '')).upper()}: {m.get('content', '')}" for m in msgs if isinstance(m, dict))
    return Response(txt, mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=firebot_chat.txt"})


if __name__ == "__main__":
    application.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
                    debug=os.environ.get("FLASK_DEBUG") == "1")
