"""VoltVault Assistant: a small chat model grounded in this app's own numbers.

Uses any OpenAI-compatible endpoint (Qwen on a local Ollama, or a hosted open model).
The model only explains: every figure it may quote is passed in FACTS, built here from
the same assessment, forecast and warranty the screens show. Help snippets are picked
in the browser by a sentence-embedding model and arrive as HELP.
"""

import os

import httpx

from .adapters.vision_ai import timeout_seconds

SYSTEM = """You are VoltVault Assistant, a helper inside a dealership app for EV battery health and trade-ins.
Answer only the question asked, in at most 80 words of plain text (no markdown, no headings).
Rules:
- Only quote numbers that appear in FACTS. Never invent a health %, price, date or mileage.
- If FACTS and HELP do not answer the question, say you don't know and suggest where in the app to look.
- Battery figures are statistical estimates, not OEM determinations or warranty decisions. Say so when it matters.
- Do not give legal, financial or safety guarantees.
- Only describe app steps (HELP) when the user asks how to do something.
- For "what next" questions, give the circularity planner's recommended next step from FACTS. Never suggest replacing, repairing or scrapping a battery unless FACTS say so."""


def _settings():
    base = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
    model = (os.getenv("AI_CHAT_MODEL", "") or os.getenv("AI_VISION_MODEL", "")).strip()
    return base, model


def configured():
    base, model = _settings()
    return bool(base and model)


def model_name():
    return _settings()[1] or None


def _months(m):
    if m is None:
        return "beyond 20 years"
    return f"{m // 12} yr {m % 12} mo" if m >= 12 else f"{m} mo"


def vehicle_facts(v):
    """Compact, model-readable summary of what the vehicle screen shows."""
    lines = [
        f"Vehicle: {v.get('year')} {v.get('make')} {v.get('model')}, VIN {v.get('vin')}, "
        f"{v.get('miles')} miles, {v.get('pack')} battery pack, in service since {v.get('in_service') or 'unknown'}.",
    ]
    h = v.get("assessment") or {}
    if h.get("interval"):
        last = h.get("last") or {}
        lines.append(
            f"Evidence assessment: battery health {h['interval'][0]}-{h['interval'][1]}% "
            f"from {h.get('count', 0)} confirmed readings, quality {h.get('quality')}; "
            f"latest reading {last.get('value')}% on {last.get('date')} from {last.get('source')}."
        )
    else:
        lines.append("Evidence assessment: not enough confirmed readings for a health range.")
    if h.get("warnings"):
        lines.append("Evidence warnings: " + "; ".join(h["warnings"]) + ".")
    f = v.get("forecast") or {}
    if f.get("estimate") is not None:
        lines.append(
            f"Bayesian forecast: about {f['estimate']}% today (80% range {f['interval'][0]}-{f['interval'][1]}%), "
            f"losing about {f.get('annual_loss')} points per year. {f.get('reason', '')}."
        )
        for t in f.get("thresholds", []):
            lines.append(f"Forecast time to {t['percent']}% health: expected {_months(t['months']['expected'])}.")
    life = v.get("life") or {}
    for t in life.get("thresholds", []):
        if t.get("months_range"):
            lo, hi = t["months_range"]
            lines.append(f"Remaining life to {t['percent']}% ({t['label']}): {lo}-{hi} months.")
    w = v.get("warranty") or {}
    if w.get("status"):
        lines.append(f"Battery warranty: {w['status']}. {w.get('reason') or ''}")
        rule = w.get("rule") or {}
        if rule:
            lines.append(
                f"Warranty rule on file ({rule.get('manufacturer')} {rule.get('model')}): "
                f"{rule.get('duration_years')} years / {rule.get('mileage_limit')} miles, "
                f"capacity threshold {rule.get('capacity_threshold')}%. Transfer: {rule.get('transfer')}."
            )
        else:
            lines.append("No warranty rule is on file for this model, so transferability is unknown.")
    c = v.get("circularity") or {}
    if c.get("label"):
        step = {
            "measure": "take a current diagnostic reading before choosing a route",
            "borderline": "keep the likely route and re-measure at the next service visit",
        }.get(c.get("status"))
        if not step:
            step = {
                "keep": "retail it as a used EV",
                "disclose": "retail it with a battery-health disclosure",
                "second_life": "plan a second-life (stationary storage) route for when the pack leaves vehicle use",
            }.get(c.get("route"), "take a current diagnostic reading")
        line = f"Circularity planner recommended next step: {step}. Planner status: {c['label']}. {c.get('reason', '')}."
        if c.get("years_to_second_life") is not None:
            line += f" Expected to reach the 70% second-life window in about {c['years_to_second_life']} years."
        if c.get("embodied_t_co2e"):
            lo, hi = c["embodied_t_co2e"]
            line += f" Manufacturing emissions embodied in this pack: {lo}-{hi} t CO2e."
        lines.insert(1, line)  # small models weigh early lines most
    r = v.get("recommendation") or {}
    if r.get("interval"):
        lines.append(f"Illustrative appraisal range: ${r['interval'][0]:,}-${r['interval'][1]:,} ({r.get('reason')}).")
    return "\n".join(lines)


def fleet_facts(plan):
    """What the dashboard's AI copilot shows, for questions asked outside a vehicle page."""
    c = plan["counts"]
    lines = [
        f"Fleet: {plan['packs']} EV packs in inventory as of {plan['as_of']}.",
        f"Circularity planner over the next {plan['horizon_years']} years: {c['keep'] + c['disclose']} packs confidently "
        f"suit retail (kept on the road), {c['second_life']} need a second-life route, {c['measure_first']} are worth "
        f"measuring before deciding, {c['borderline']} are borderline.",
        f"Manufacturing emissions embodied in retail-routed packs: {plan['embodied_t_co2e_in_use'][0]}-"
        f"{plan['embodied_t_co2e_in_use'][1]} t CO2e; capacity in use {plan['mwh_in_use'][0]}-{plan['mwh_in_use'][1]} MWh.",
    ]
    by_id = {i["id"]: i for i in plan["items"]}
    queue = [by_id[i] for i in plan["measure_next"][:3] if i in by_id]
    if queue:
        lines.append(
            "Batteries to measure next, ranked by the planner (state them in this order): "
            + "; ".join(
                f"#{n} {i['year']} {i['make']} {i['model']} (stock {i['stock']}): one reading adds about "
                f"{round(i['value_of_reading'] * 100)} points of decision confidence"
                for n, i in enumerate(queue, 1)
            )
            + "."
        )
    else:
        lines.append(
            "Batteries to measure next: none. Current evidence settles every pack's route over the "
            f"{plan['horizon_years']}-year horizon, so another reading would not change a decision."
        )
    last = plan["pipeline"][-1] if plan["pipeline"] else None
    if last:
        lines.append(
            f"Second-life supply forecast: about {last['mwh']} MWh from {last['packs']} packs expected to fall below "
            f"70% by {last['year']}."
        )
    return "\n".join(lines)


def reply(messages, facts, help_snippets):
    base, model = _settings()
    headers = {}
    if os.getenv("AI_API_KEY", "").strip():
        headers["Authorization"] = "Bearer " + os.getenv("AI_API_KEY", "").strip()
    context = "FACTS:\n" + (facts or "No data available.")
    if help_snippets:
        context += "\n\nHELP:\n" + "\n---\n".join(help_snippets)
    body = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 250,
        "messages": [{"role": "system", "content": SYSTEM + "\n\n" + context}, *messages],
    }
    with httpx.Client(timeout=timeout_seconds()) as client:
        response = client.post(base + "/chat/completions", json=body, headers=headers)
        response.raise_for_status()
        text = response.json()["choices"][0]["message"]["content"] or ""
    # Some open models emit their reasoning; only the answer is shown.
    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    return text.strip()[:4000]
