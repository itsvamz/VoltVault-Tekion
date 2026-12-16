"""The appraisal graph (TECH_PLAN "Appraisal agent").

    gather ─┬─ no confirmed reading ─> capture_requested ─> end
            └─> read_screen ─> health ─> life ─> price ─┬─ no offer possible ─> blocked ─> end
                                                         └─> explain ─> approve ─┬─ accept ─> send ─> end
                                                                                  └─ edit / reject ─> price

`approve` calls LangGraph's interrupt(): the run stops there and its checkpoint is saved
in the app database. A decision may arrive hours later on another server; the graph is
rebuilt, reads the checkpoint and resumes inside `approve`.
"""

import contextvars
import operator
import uuid
from functools import wraps
from typing import Annotated, TypedDict

from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from .. import registry
from ..store import all_records, engine, get, now, put, serialize_write, today
from . import VERSION, checkpoint, explain, tools, trace

NODES = ["gather", "read_screen", "health", "life", "price", "explain", "approve", "send"]
BRANCHES = ["capture_requested", "blocked"]


class State(TypedDict, total=False):
    run_id: str
    dealer: str
    vehicle_id: str
    gathered: dict
    screen: dict
    health: dict
    life: dict
    price: dict
    offer: dict | None
    explanation: dict
    decision: dict
    history: Annotated[list, operator.add]
    outcome: str
    task: dict
    result: dict


class Conflict(Exception):
    """The run is not in a state that accepts this request."""


_calls = contextvars.ContextVar("agent_tool_calls", default=None)


def versions():
    return dict(registry.versions(), agent=VERSION)


def call(tool, **args):
    """Invoke a LangChain tool and record the call on the current step."""
    out = tool.invoke(args)
    calls = _calls.get()
    if calls is not None:
        calls.append({"tool": tool.name, "args": args, "how": tools.HOW.get(tool.name), "at": now()})
    return out


def _inputs(state):
    keep = ("vehicle_id", "decision")
    return {k: state.get(k) for k in keep if state.get(k) is not None}


def traced(name):
    """Record a node as one agent_steps row: inputs, outputs, tool calls, model versions, times."""

    def wrap(fn):
        @wraps(fn)
        def node(state):
            run, dealer = state["run_id"], state["dealer"]
            step = trace.begin_step(run, dealer, name, _inputs(state))
            calls = []
            token = _calls.set(calls)
            try:
                out = fn(state)
            except GraphInterrupt:
                trace.end_step(step, dealer, "waiting", tool_calls=calls, outputs={"waiting_for": "manager decision"})
                trace.update_run(run, dealer, status="awaiting_approval", node=name)
                raise
            except Exception as e:
                trace.end_step(step, dealer, "failed", tool_calls=calls, error=type(e).__name__)
                raise
            finally:
                _calls.reset(token)
            outputs = {k: v for k, v in out.items() if k != "history"}
            extra = {}
            if name == "approve":
                d = out["decision"]
                extra = {"approver": d.get("actor"), "reason": d.get("reason")}
            trace.end_step(step, dealer, "done", outputs=outputs, tool_calls=calls, model_versions=versions(), **extra)
            trace.update_run(run, dealer, node=name)
            return out

        return node

    return wrap


def _session():
    s = Session(engine)
    serialize_write(s)
    return s


# --- nodes -----------------------------------------------------------------------------


@traced("gather")
def gather(state):
    d, vid = state["dealer"], state["vehicle_id"]
    return {
        "gathered": {
            "vehicle": call(tools.vehicle_record, dealer=d, vehicle_id=vid),
            "vin_decode": call(tools.decode_vin, dealer=d, vehicle_id=vid),
            "tekion": call(tools.tekion_record, dealer=d, vehicle_id=vid),
            "readings": call(tools.confirmed_readings, dealer=d, vehicle_id=vid),
        }
    }


def after_gather(state):
    return "capture_requested" if not state["gathered"]["readings"]["count"] else "read_screen"


@traced("capture_requested")
def capture_requested(state):
    """No confirmed reading: put a capture task on the work queue and stop."""
    d, vid = state["dealer"], state["vehicle_id"]
    task_id = "capture-" + vid
    with _session() as s:
        task = get(s, "task", task_id, d)
        if not task or task.get("state") != "open":
            v = get(s, "vehicle", vid, d)
            task = {
                "id": task_id,
                "kind": "capture",
                "vehicle": vid,
                "stock": v.get("stock"),
                "state": "open",
                "reason": "AI appraisal needs a confirmed battery reading",
                "run": state["run_id"],
                "created_at": now(),
            }
            put(s, "task", task_id, task, d)
            if not get(s, "visit", vid, d):
                put(s, "visit", vid, {"id": vid, "vehicle": vid, "ro": "Not given", "state": "Inspection open"}, d)
        s.commit()
    return {"outcome": "capture_requested", "task": task}


@traced("read_screen")
def read_screen(state):
    rows = [r for r in state["gathered"]["readings"]["readings"] if r.get("attachment")]
    if not rows:
        return {"screen": {"status": "skipped", "reason": "No photo on file for the confirmed readings"}}
    return {"screen": call(tools.read_screen, dealer=state["dealer"], reading_id=rows[-1]["id"])}


@traced("health")
def health(state):
    return {"health": call(tools.model_h, dealer=state["dealer"], vehicle_id=state["vehicle_id"])}


@traced("life")
def life(state):
    return {"life": call(tools.model_l, dealer=state["dealer"], vehicle_id=state["vehicle_id"])}


@traced("price")
def price(state):
    p = call(tools.model_p, dealer=state["dealer"], vehicle_id=state["vehicle_id"])
    d = state.get("decision") or {}
    if not p["interval"]:
        offer = None
    elif d.get("action") == "edit":
        offer = {"amount": d["amount"], "source": "manager edit", "reason": d["reason"]}
    else:
        offer = {"amount": p["draft_offer"], "source": "model"}
    return {"price": p, "offer": offer}


def after_price(state):
    return "explain" if state.get("offer") else "blocked"


@traced("blocked")
def blocked(state):
    return {"outcome": "blocked"}


@traced("explain")
def explain_node(state):
    return {"explanation": explain.draft(state)}


@traced("approve")
def approve(state):
    decision = interrupt({"offer": state["offer"], "explanation": state["explanation"]["text"]})
    return {"decision": decision, "history": [decision]}


def after_approve(state):
    return "send" if state["decision"]["action"] == "accept" else "price"


@traced("send")
def send(state):
    """Write the immutable decision, then the outbox entry. Both ids come from the run id,
    so a repeated send writes nothing new."""
    from .. import main
    from ..adapters import tekion
    from ..platform import outbox

    run, d, vid = state["run_id"], state["dealer"], state["vehicle_id"]
    a = {"dealer": d, "role": state["decision"].get("actor", "manager")}
    decision_id, outbox_id = "agent-" + run, "agent-" + run
    with _session() as s:
        existing = get(s, "decision", decision_id, d)
        if existing:
            out = get(s, "tekion_outbox", outbox_id, d)
            return {"outcome": "sent", "result": {"decision_id": decision_id, "outbox_id": outbox_id, "delivered": bool(out and out.get("delivered")), "channel": (out or {}).get("channel"), "state": (out or {}).get("state")}}
        v = get(s, "vehicle", vid, d)
        h = main.assessment(s, v, a)
        policy = main.current_policy(s, a)
        rec = main.appraisal(h, v["base"], v["included"], policy, main._pricing(s, v, a, h, policy))
        if rec["interval"] != state["price"]["interval"] or v["revision"] != state["gathered"]["vehicle"]["revision"]:
            return {"outcome": "stale"}
        amount = state["offer"]["amount"]
        record = {
            "id": decision_id,
            "vehicle": vid,
            "revision": v["revision"],
            "assessment": h,
            "policy": policy,
            "base": v["base"],
            "base_source": v.get("base_source", "Synthetic dealer appraisal"),
            "base_effective_date": v.get("base_effective_date", str(today())),
            "included": v["included"],
            "recommendation": rec,
            "customer_note": "Your offer uses the available battery readings and warranty verification status. Ask us to walk through the evidence considered.",
            "accepted": amount,
            "models": dict(main.model_snapshot(s, v, a, h, rec), versions=versions()),
            "reason": state["decision"].get("reason", ""),
            "agent_run": run,
            "agent_history": state.get("history", []),
            "explanation": state["explanation"]["text"],
            "actor": a["role"],
            "at": now(),
        }
        v["decision_revision"] = v.get("decision_revision", 0) + 1
        put(s, "vehicle", vid, v, d)
        put(s, "decision", decision_id, record, d)
        payload = tekion.appraisal_payload(v, {"recommendation": rec, "assessment": h, "policy": policy}, d, now(), models=versions())
        payload["decision"] = {"accepted": amount, "approved_by": a["role"], "agent_run": run}
        outbox.enqueue(s, d, outbox_id, v, payload, version=v["decision_revision"])
        for action in ("AI appraisal approved", "Battery appraisal queued in Tekion outbox"):
            aid = uuid.uuid4().hex
            put(s, "audit", aid, {"id": aid, "entity": vid, "action": action, "actor": a["role"], "at": now()}, d)
        s.commit()
    # Delivery happens after the decision is committed, outside the write lock.
    r = outbox.deliver(d, outbox_id)
    return {"outcome": "sent", "result": {"decision_id": decision_id, "outbox_id": outbox_id, "delivered": bool(r.get("delivered")), "channel": r.get("channel"), "state": r.get("state")}}


def build(saver):
    g = StateGraph(State)
    for name, fn in [
        ("gather", gather), ("capture_requested", capture_requested), ("read_screen", read_screen),
        ("health", health), ("life", life), ("price", price), ("blocked", blocked),
        ("explain", explain_node), ("approve", approve), ("send", send),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "gather")
    g.add_conditional_edges("gather", after_gather, ["capture_requested", "read_screen"])
    g.add_edge("capture_requested", END)
    g.add_edge("read_screen", "health")
    g.add_edge("health", "life")
    g.add_edge("life", "price")
    g.add_conditional_edges("price", after_price, ["explain", "blocked"])
    g.add_edge("blocked", END)
    g.add_edge("explain", "approve")
    g.add_conditional_edges("approve", after_approve, ["send", "price"])
    g.add_edge("send", END)
    return g.compile(checkpointer=saver)


# --- entry points used by the routes ---------------------------------------------------

STATUS = {"capture_requested": "capture_requested", "sent": "sent", "blocked": "blocked", "stale": "stale"}
SUMMARY_KEYS = ("gathered", "screen", "health", "life", "price", "offer", "explanation", "decision", "history", "outcome", "task", "result")


def _config(run_id):
    return {"configurable": {"thread_id": run_id}}


def _finish(graph, run_id, dealer):
    st = graph.get_state(_config(run_id))
    values = {k: st.values.get(k) for k in SUMMARY_KEYS if st.values.get(k) is not None}
    if st.next:
        status = "awaiting_approval"
    else:
        status = STATUS.get(st.values.get("outcome"), "failed")
    trace.update_run(run_id, dealer, status=status, **values)


def start(dealer, vehicle_id, actor_role):
    run_id = uuid.uuid4().hex
    with Session(engine) as s:
        v = get(s, "vehicle", vehicle_id, dealer)
    trace.create_run(run_id, dealer, vehicle_id, {"stock": v.get("stock"), "started_by": actor_role, "versions": versions(), "llm": explain.model_label()})
    with checkpoint.saver() as cp:
        graph = build(cp)
        try:
            graph.invoke({"run_id": run_id, "dealer": dealer, "vehicle_id": vehicle_id, "history": []}, _config(run_id))
        except Exception:
            trace.update_run(run_id, dealer, status="failed")
            raise
        _finish(graph, run_id, dealer)
    return run_id


def decide(dealer, run_id, decision):
    """Resume a paused run with a manager's decision. A second accept of a sent run is a no-op."""
    if not trace.claim(run_id, dealer, "awaiting_approval", "deciding"):
        run = trace.get_run(run_id, dealer)
        if run and run["status"] == "sent" and decision["action"] == "accept":
            return run_id
        raise Conflict(f"This appraisal is {run['status'].replace('_', ' ') if run else 'missing'}; it is not waiting for a decision")
    with checkpoint.saver() as cp:
        graph = build(cp)
        try:
            graph.invoke(Command(resume=decision), _config(run_id))
        except Exception:
            trace.update_run(run_id, dealer, status="awaiting_approval")
            raise
        _finish(graph, run_id, dealer)
    return run_id


def view(dealer, run_id):
    run = trace.get_run(run_id, dealer)
    if not run:
        return None
    return dict(run, steps=trace.steps(run_id, dealer), nodes=NODES)


def waiting(dealer):
    return [
        {k: r.get(k) for k in ("id", "vehicle", "stock", "status", "created_at", "updated_at", "offer", "price")}
        for r in trace.list_runs(dealer, status="awaiting_approval")
    ]


def open_tasks(dealer):
    with Session(engine) as s:
        return [t for t in all_records(s, "task", dealer) if t.get("state") == "open"]
