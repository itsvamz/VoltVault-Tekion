"""Offer explanation: a deterministic template, or an LLM draft that must pass the number-match check.

The LLM writes text only. Its prompt holds nothing but the tool outputs (`facts`). Every
number in its draft must equal, after formatting, a number in those outputs; otherwise
the run uses the template and records why (TECH_PLAN "No LLM in the number path").
A claim check then rejects drafts that misstate which model priced the car or which
prior the health estimate used, or that leak raw tool field names: a real qwen3-vl 2B
draft on EV-2508 passed the number check while saying Model P set the price.

Model choice, by environment only:
- ANTHROPIC_API_KEY set: Anthropic through langchain-anthropic (model AGENT_ANTHROPIC_MODEL).
- else AI_BASE_URL and AI_CHAT_MODEL set: any OpenAI-compatible endpoint (AI_API_KEY).
- else: no model; the template writes the explanation.
LangSmith tracing is off unless LANGSMITH_TRACING=true and LANGSMITH_API_KEY are set.
"""

import json
import logging
import os
import re

log = logging.getLogger("voltvault.agent")

DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"

SYSTEM = """You draft a short explanation of a used EV trade-in offer for a dealership manager.
Write at most 90 words of plain text, no markdown, no lists, no em dashes.
Use only the facts in TOOL OUTPUTS. Copy every number exactly as it appears there. Do not
compute, round, convert or add any number of your own (no sums, differences, percentages or unit conversions).
Say which figures are ranges. If the car is outside the model's training range, say the fleet prior is used.
Say that remaining life comes from Model L if the life output's "applied" is "model_l", otherwise from the
forecast because Model L is not shipped yet. If the price output has a "replacement" with a nonzero "amount", say the
chance of falling below that health without warranty cover. If "uncapped" is set, say the dealer cap limits the
adjustment. If "needs_measured_test" is true, ask for a measured capacity test. Say the price comes from
Model P if the price output's "applied" is "model_p", otherwise from the dealer pricing rule because Model P
is not shipped yet. The manager approves the offer; do not say it is final."""


def chat_model():
    """The configured LangChain chat model, or None for the template.

    max_retries=0: AI_TIMEOUT_SECONDS is the whole budget. With the clients' default of
    two retries a slow endpoint took three timeouts before the template took over."""
    timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "25"))
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=os.getenv("AGENT_ANTHROPIC_MODEL", "").strip() or DEFAULT_ANTHROPIC_MODEL,
            max_tokens=300,
            temperature=0,
            timeout=timeout,
            max_retries=0,
        )
    base = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
    model = (os.getenv("AI_CHAT_MODEL", "") or os.getenv("AI_VISION_MODEL", "")).strip()
    if base and model:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            base_url=base,
            model=model,
            api_key=os.getenv("AI_API_KEY", "").strip() or "not-needed",
            temperature=0,
            max_tokens=300,
            timeout=timeout,
            max_retries=0,
        )
    return None


def model_label():
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        return "anthropic:" + (os.getenv("AGENT_ANTHROPIC_MODEL", "").strip() or DEFAULT_ANTHROPIC_MODEL)
    m = (os.getenv("AI_CHAT_MODEL", "") or os.getenv("AI_VISION_MODEL", "")).strip()
    return ("openai-compatible:" + m) if os.getenv("AI_BASE_URL", "").strip() and m else None


# --- numbers ---------------------------------------------------------------------------

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in_text(text):
    """Every number written in the text, as floats. Signs and currency are ignored, so
    "-$456", "$456" and "456" are the same number; "9,800" is 9800."""
    out = []
    for m in _NUMBER.finditer(text):
        raw = m.group(0).rstrip(",").replace(",", "")
        try:
            out.append(float(raw))
        except ValueError:
            continue
    return out


def numbers_in_facts(facts):
    """Every number in the tool outputs, including numbers inside strings (dates, labels)."""
    found = []

    def walk(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            found.append(float(x))
        elif isinstance(x, str):
            found.extend(numbers_in_text(x))
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)

    walk(facts)
    return found


def _forms(x):
    """The values a tool number may take once formatted: itself, rounded to 0 or 1 decimal places,
    without its sign."""
    x = abs(x)
    return {round(x, 6), float(round(x)), round(x, 1)}


def unmatched_numbers(text, facts):
    allowed = set()
    for f in numbers_in_facts(facts):
        allowed |= _forms(f)
    return [n for n in numbers_in_text(text) if round(n, 6) not in allowed]


# --- reasoning -------------------------------------------------------------------------

_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_OPEN_THINK = re.compile(r"<think>", re.I)


def strip_reasoning(text):
    """Remove a reasoning model's <think>...</think> blocks before any check. An unclosed
    <think> means the reasoning was cut off before an answer, so nothing after it counts.
    (Ollama returns qwen3's reasoning in a separate field the client ignores; other
    servers put it inline.)"""
    text = _THINK.sub("", text)
    m = _OPEN_THINK.search(text)
    return (text[: m.start()] if m else text).strip()


# --- claims ----------------------------------------------------------------------------

_FIELD_NAMES = re.compile(r"\bmodel_p\b|\bmodel_l\b|\"applied\"|\binside_training_range\b|\bprice_model\b", re.I)
_SAYS_MODEL_P_PRICED = re.compile(r"(?:price|offer)[^.]*\b(?:comes|come|is|are)\s+(?:from|by)\s+model p\b|\bmodel p\b[^.]*\b(?:sets|set|priced|prices)\b", re.I)
_SAYS_RULE_PRICED = re.compile(r"(?:dealer )?pricing rule because model p is not shipped", re.I)
_SAYS_MODEL_L = re.compile(r"\b(?:life|years)\b[^.]*\b(?:comes|come|is|are)\s+(?:from|by)\s+model l\b", re.I)
_SAYS_LINE = re.compile(r"because model l is not shipped", re.I)
_SAYS_FLEET_PRIOR = re.compile(r"\bfleet prior\b[^.]*\b(?:is|was|are)\s+used\b|\buses? the fleet prior\b", re.I)


def contradictions(text, facts):
    """Statements in the draft that the tool outputs contradict. Numbers are checked elsewhere."""
    out = []
    applied = (facts.get("price") or {}).get("applied", "rule")
    if _FIELD_NAMES.search(text):
        out.append("it quotes internal field names")
    if applied != "model_p" and _SAYS_MODEL_P_PRICED.search(text):
        out.append("it says Model P set the price, but the pricing rule did")
    if applied == "model_p" and _SAYS_RULE_PRICED.search(text):
        out.append("it says the pricing rule set the price, but Model P did")
    learned = (facts.get("life") or {}).get("applied") == "model_l"
    if not learned and _SAYS_MODEL_L.search(text):
        out.append("it says Model L set the remaining life, but the forecast did")
    if learned and _SAYS_LINE.search(text):
        out.append("it says Model L is not shipped, but Model L set the remaining life")
    if (facts.get("health") or {}).get("inside_training_range") is not False and _SAYS_FLEET_PRIOR.search(text):
        out.append("it says the fleet prior is used, but the car is inside the model's training range")
    return out


# --- text ------------------------------------------------------------------------------


def _money(x):
    return ("-$" if x < 0 else "$") + f"{abs(round(x)):,}"


def _range(xs, fmt=str, unit=""):
    return f"{fmt(xs[0])}{unit} to {fmt(xs[1])}{unit}"


def facts_for(state):
    """The tool outputs the explanation may use: nothing else reaches the prompt."""
    v = state.get("gathered", {}).get("vehicle", {})
    return {
        "vehicle": {k: v.get(k) for k in ("year", "make", "model", "trim", "miles", "pack")},
        "health": state.get("health"),
        "life": state.get("life"),
        "price": state.get("price"),
        "offer": state.get("offer"),
    }


def template(facts):
    v, h, life, p, offer = (facts.get(k) or {} for k in ("vehicle", "health", "life", "price", "offer"))
    parts = [f"{v.get('year')} {v.get('make')} {v.get('model')}, {v.get('miles'):,} miles."]
    if h.get("interval"):
        parts.append(
            f"Battery health {_range(h['interval'], unit='%')} ({h['range_level']}% range) from "
            f"{h['reading_dates']} confirmed reading date{'s' if h['reading_dates'] != 1 else ''}; evidence quality {h['quality']}."
        )
    if h.get("inside_training_range") is False:
        parts.append(h["domain_message"] + ".")
    rows = sorted(life.get("thresholds", []), key=lambda t: -t["percent"])
    below = [t for t in rows if t["state"] == "at_or_below"]
    ahead = next((t for t in rows if t["state"] == "projected" and t.get("years_range")), None)
    if below:
        parts.append(f"The forecast is already at or below {below[-1]['percent']:g}% health.")
    if ahead:
        lo, hi = ahead["years_range"]
        more = " or more" if ahead["open_ended"] else ""
        parts.append(f"Forecast reaches {ahead['percent']:g}% health in {lo} to {hi} years{more}.")
    elif life.get("status") and not below:
        parts.append(f"Remaining life: {life['reason']}.")
    if life.get("applied") == "model_l":
        parts.append("Life comes from Model L.")
    else:
        parts.append("Life comes from the Bayesian forecast because Model L is not shipped yet.")
    if h.get("needs_measured_test"):
        parts.append("The pack is old enough that a measured capacity test is needed before relying on this.")
    if p.get("interval"):
        adj = p.get("adjustment") or [0, 0]
        parts.append(
            f"Starting value {_money(p['starting_value'])}; battery adjustment {_range(adj, _money)} "
            f"({p['range_level']}% range); suggested offer {_range(p['interval'], _money)}."
        )
        risk = p.get("replacement") or {}
        if risk.get("amount"):
            parts.append(
                f"Chance of falling below {risk['below_percent_health']}% health within {p['horizon_years']} years without warranty cover: "
                f"{risk['chance_percent']}%, against {risk['typical_chance_percent']}% for a typical car."
            )
        if p.get("uncapped"):
            parts.append("The dealer cap limits the battery adjustment.")
        if p.get("applied") == "model_p":
            parts.append("The price comes from Model P, learned from measured trade-ins.")
        else:
            parts.append("The price comes from the dealer pricing rule because Model P is not shipped yet.")
    if offer.get("amount") is not None:
        who = "the manager's edit" if offer.get("source") == "manager edit" else "the midpoint of the suggested range"
        parts.append(f"Draft offer {_money(offer['amount'])}, {who}. A manager approves it before it goes to Tekion.")
    return " ".join(parts)


def draft(state, llm=None):
    """Explanation text plus how it was made. Falls back to the template on any LLM problem."""
    facts = facts_for(state)
    text = template(facts)
    problems = unmatched_numbers(text, facts)
    if problems:  # the template only formats tool numbers; this guards future edits to it
        raise AssertionError(f"Template produced numbers outside the tool outputs: {problems}")
    if contradictions(text, facts):
        raise AssertionError(f"Template contradicts the tool outputs: {contradictions(text, facts)}")
    model = llm if llm is not None else chat_model()
    if model is None:
        return {"text": text, "source": "template", "model": None, "fallback_reason": None}
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = [SystemMessage(SYSTEM), HumanMessage("TOOL OUTPUTS:\n" + json.dumps(facts, indent=1, default=str))]
    label = model_label() or type(model).__name__
    try:
        reply = model.invoke(prompt)
        written = reply.content if isinstance(reply.content, str) else " ".join(
            c.get("text", "") for c in reply.content if isinstance(c, dict)
        )
        written = strip_reasoning(written)
    except Exception as e:  # network, quota, timeout: the template is always available
        log.warning("Agent LLM draft failed (%s); template used", type(e).__name__)
        return {"text": text, "source": "template", "model": label, "fallback_reason": f"LLM call failed: {type(e).__name__}"}
    bad = unmatched_numbers(written, facts)
    wrong = contradictions(written, facts) if written and not bad else []
    if not written or bad or wrong:
        reason = (
            "LLM draft was empty" if not written
            else f"LLM draft had numbers not in the tool outputs: {bad}" if bad
            else "LLM draft contradicted the tool outputs: " + "; ".join(wrong)
        )
        log.warning("Agent explanation fell back to the template: %s", reason)
        return {"text": text, "source": "template", "model": label, "fallback_reason": reason, "rejected_draft": written}
    return {"text": written, "source": "llm", "model": label, "fallback_reason": None}
