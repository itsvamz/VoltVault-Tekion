import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ClipboardList, Pencil, Sparkles, X } from "lucide-react";
import { How, type ExplainKey } from "./explain";
import { ErrorBox, money } from "./core";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;

type Step = {
  id: string;
  node: string;
  status: "running" | "done" | "waiting" | "failed";
  outputs?: Record<string, any> | null;
  tool_calls?: { tool: string; how: string | null }[];
  approver?: string;
  reason?: string;
};
type Offer = {
  amount: number;
  source: "model" | "manager edit";
  reason?: string;
};
export type AgentRun = {
  id: string;
  vehicle: string;
  stock?: string;
  status:
    | "running"
    | "deciding"
    | "awaiting_approval"
    | "sent"
    | "capture_requested"
    | "blocked"
    | "stale"
    | "failed";
  steps: Step[];
  nodes: string[];
  offer?: Offer | null;
  price?: {
    interval: number[] | null;
    adjustment: number[] | null;
    range_level: number;
    reason: string;
    applied?: "model_p" | "rule";
  };
  health?: {
    interval: number[] | null;
    range_level: number;
    quality: string;
    inside_training_range: boolean | null;
    domain_message: string | null;
  };
  life?: {
    thresholds: {
      percent: number;
      state: string;
      years_range: number[] | null;
      open_ended: boolean;
    }[];
  };
  explanation?: {
    text: string;
    source: "template" | "llm";
    model: string | null;
    fallback_reason: string | null;
  };
  result?: {
    delivered: boolean;
    channel: string;
    decision_id: string;
    state?: string;
  };
  task?: { id: string };
};

const LABEL: Record<string, string> = {
  gather: "Gather",
  read_screen: "Read screen",
  health: "Health",
  life: "Life",
  price: "Price",
  explain: "Explain",
  approve: "Approve",
  send: "Send",
  capture_requested: "Capture requested",
  blocked: "Stopped",
};

const TOOL_HOW: Record<string, ExplainKey> = {
  model_h: "measured_health",
  model_l: "remaining_life",
  model_p: "suggested_appraisal",
  read_screen: "ocr",
};

function stepSummary(node: string, o: Record<string, any> | null | undefined) {
  if (!o) return null;
  if (node === "gather") {
    const g = o.gathered;
    return `${g.readings.count} confirmed reading${g.readings.count === 1 ? "" : "s"} · record from ${g.tekion.source || "dealer system"} · VIN decode: ${g.vin_decode.status}`;
  }
  if (node === "read_screen") {
    const s = o.screen;
    if (s.status === "skipped") return s.reason;
    return s.reader_value == null
      ? `Reader gave no value; the confirmed ${s.confirmed_value}% is used`
      : `Reader ${s.reader_value}%, confirmed ${s.confirmed_value}% is used`;
  }
  if (node === "health" && o.health.interval)
    return `${o.health.interval.join("–")}% (${o.health.range_level}% range), evidence ${o.health.quality}`;
  if (node === "life") {
    const t = o.life.thresholds.find(
      (x: any) => x.state === "projected" && x.years_range,
    );
    return t
      ? `${t.percent}% health in ${t.years_range.join("–")} yrs${t.open_ended ? " or more" : ""} (Bayesian forecast)`
      : "No crossing projected (Bayesian forecast)";
  }
  if (node === "price")
    return o.price.interval
      ? `${o.price.interval.map(money).join(" – ")} (${o.price.range_level}% range; ${o.price.applied === "model_p" ? "Model P" : "dealer pricing rule"})`
      : o.price.reason;
  if (node === "explain")
    return o.explanation.source === "llm"
      ? `Drafted by ${o.explanation.model}; every number matched a tool output`
      : o.explanation.fallback_reason
        ? `Template used: ${o.explanation.fallback_reason}`
        : "Written from a fixed template, using only the numbers above";
  if (node === "approve")
    return o.decision
      ? `${o.decision.action} by ${o.decision.actor}${o.decision.reason ? `: ${o.decision.reason}` : ""}`
      : null;
  if (node === "send") return o.result ? syncLabel(o.result) : null;
  if (node === "capture_requested")
    return "Capture task added to the work queue";
  return null;
}

/** Where an approved appraisal is: the outbox state from the write-back worker. */
export function syncLabel(r: { delivered: boolean; state?: string }) {
  if (r.delivered || r.state === "sent") return "Delivered to Tekion";
  if (r.state === "waiting") return "Approved. Waiting to sync with Tekion";
  if (r.state === "failed") return "Approved. Sync stopped retrying";
  if (r.state === "shadow") return "Approved. Not posted (shadow mode)";
  return "Sent to Tekion outbox";
}

function Timeline({ run }: { run: AgentRun }) {
  const last = (node: string) =>
    [...run.steps].reverse().find((s) => s.node === node);
  const branches = ["capture_requested", "blocked"].filter((n) => last(n));
  const order = branches.length
    ? [...run.nodes.filter((n) => last(n)), ...branches]
    : run.nodes;
  return (
    <ol className="agent-steps" aria-label="AI appraisal steps">
      {order.map((node) => {
        const s = last(node);
        const skipped =
          node === "read_screen" && s?.outputs?.screen?.status === "skipped";
        const status = !s
          ? "not reached"
          : skipped
            ? "skipped"
            : s.status === "waiting"
              ? "waiting for you"
              : s.status;
        const how = s?.tool_calls?.map((c) => TOOL_HOW[c.tool]).find(Boolean);
        return (
          <li
            key={node}
            className={`agent-step ${status.replace(/ /g, "-")}`}
            data-testid={`agent-step-${node}`}
          >
            <span className="agent-dot" aria-hidden="true" />
            <div>
              <strong>{LABEL[node]}</strong> <small>{status}</small>
              {s?.status !== "waiting" && (
                <p>
                  {stepSummary(node, s?.outputs)}
                  {how && (
                    <>
                      {" "}
                      <How k={how} align="start" />
                    </>
                  )}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Appraisal desk: start an AI appraisal, follow its steps and approve, edit or reject the draft. */
export function AgentPanel({
  vehicleId,
  api,
}: {
  vehicleId: string;
  api: Api;
}) {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["agent-runs", vehicleId],
    queryFn: () =>
      api<{ items: { id: string }[] }>(
        `/agent-appraisals?vehicle_id=${encodeURIComponent(vehicleId)}`,
      ),
  });
  const latest = list.data?.items[0]?.id;
  const run = useQuery({
    queryKey: ["agent-run", latest],
    queryFn: () => api<AgentRun>(`/agent-appraisals/${latest}`),
    enabled: !!latest,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"" | "edit" | "reject">("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");

  async function act(path: string, body: unknown) {
    setBusy(true);
    setError("");
    try {
      const r = await api<AgentRun>(path, body);
      qc.setQueryData(["agent-run", r.id], r);
      await qc.invalidateQueries({ queryKey: ["agent-runs"] });
      await qc.invalidateQueries({ queryKey: ["agent-drafts"] });
      if (r.status === "sent") {
        await qc.invalidateQueries({ queryKey: ["vehicle", vehicleId] });
        await qc.invalidateQueries({ queryKey: ["tekion"] });
      }
      if (r.status === "capture_requested")
        await qc.invalidateQueries({ queryKey: ["tasks"] });
      setMode("");
      setAmount("");
      setReason("");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const start = () => act(`/vehicles/${vehicleId}/agent-appraisals`, {});
  const decide = (action: "accept" | "edit" | "reject") =>
    act(`/agent-appraisals/${latest}/decision`, {
      action,
      amount: action === "edit" ? Number(amount) : null,
      reason,
    });

  const r = run.data;
  const finished = r && r.status !== "awaiting_approval";
  return (
    <section
      className="card agent-panel"
      id="ai-appraisal"
      aria-labelledby="agent-title"
      data-testid="agent-panel"
    >
      <div className="how-title">
        <h2 id="agent-title">
          <Sparkles size={16} /> AI appraisal
        </h2>
        <How k="agent_appraisal" />
      </div>
      {!latest || !r ? (
        <p className="muted small">
          Runs the health model, the life forecast and the pricing rule, drafts
          an explanation, then waits for you. Nothing goes to Tekion until you
          approve.
        </p>
      ) : (
        <Timeline run={r} />
      )}

      {r?.status === "awaiting_approval" && r.offer && (
        <div className="agent-draft" data-testid="agent-draft">
          <div className="offer">
            <small>
              Drafted offer
              {r.offer.source === "manager edit" ? " (your edit)" : ""}{" "}
              <How k="suggested_appraisal" align="start" />
            </small>
            <strong>{money(r.offer.amount)}</strong>
            {r.price?.interval && (
              <small>
                Suggested range {r.price.interval.map(money).join(" – ")} (
                {r.price.range_level}% range)
              </small>
            )}
          </div>
          {r.health?.inside_training_range === false && (
            <div className="warning">{r.health.domain_message}.</div>
          )}
          <details>
            <summary>Read the explanation</summary>
            <p className="agent-explanation">{r.explanation?.text}</p>
            <p className="muted small">
              {r.explanation?.source === "llm"
                ? `Text drafted by ${r.explanation.model}. Every number was checked against the tool outputs.`
                : "Text written from a fixed template."}
            </p>
          </details>
          {mode && (
            <div className="agent-edit">
              {mode === "edit" && (
                <label>
                  Edited offer (USD)
                  <input
                    type="number"
                    value={amount}
                    onChange={(e) => setAmount(e.target.value)}
                  />
                </label>
              )}
              <label>
                Reason (at least 10 characters)
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <div className="agent-actions">
                <button
                  className="primary"
                  disabled={
                    busy ||
                    reason.trim().length < 10 ||
                    (mode === "edit" && !amount)
                  }
                  onClick={() => decide(mode)}
                >
                  {mode === "edit"
                    ? "Save edit and redraft"
                    : "Reject and redraft"}
                </button>
                <button onClick={() => setMode("")} disabled={busy}>
                  Cancel
                </button>
              </div>
            </div>
          )}
          {!mode && (
            <div className="agent-actions">
              <button
                className="primary"
                disabled={busy}
                onClick={() => decide("accept")}
              >
                <Check size={16} /> Approve
              </button>
              <button disabled={busy} onClick={() => setMode("edit")}>
                <Pencil size={15} /> Edit
              </button>
              <button disabled={busy} onClick={() => setMode("reject")}>
                <X size={15} /> Reject
              </button>
            </div>
          )}
        </div>
      )}

      {r?.status === "sent" && (
        <div className="success" role="status" data-testid="agent-sent">
          {r.result ? syncLabel(r.result) : "Sent to Tekion outbox"}
          {r.offer ? ` · ${money(r.offer.amount)}` : ""}
        </div>
      )}
      {r?.status === "capture_requested" && (
        <div className="warning">
          No confirmed battery reading yet. A capture task is on the{" "}
          <Link to="/work-queue">work queue</Link>.
        </div>
      )}
      {r?.status === "blocked" && (
        <div className="warning">{r.price?.reason}.</div>
      )}
      {r?.status === "stale" && (
        <div className="warning">
          The evidence changed before sending. Start a new AI appraisal.
        </div>
      )}
      {(!latest || finished) && (
        <button className="wide" disabled={busy} onClick={start}>
          <Sparkles size={15} />{" "}
          {busy
            ? "Running…"
            : latest
              ? "Run a new AI appraisal"
              : "Start AI appraisal"}
        </button>
      )}
      <ErrorBox error={error} />
    </section>
  );
}

type Draft = {
  id: string;
  vehicle: string;
  stock: string;
  offer: Offer | null;
  price: { interval: number[] | null } | null;
};

/** Dashboard copilot (managers): AI appraisals paused for a decision. */
export function AgentDrafts({ api }: { api: Api }) {
  const q = useQuery({
    queryKey: ["agent-drafts"],
    queryFn: () =>
      api<{ items: Draft[] }>("/agent-appraisals?status=awaiting_approval"),
  });
  const items = q.data?.items ?? [];
  return (
    <article className="ai-tile ai-drafts" data-testid="agent-drafts">
      <h3>
        <ClipboardList size={16} /> Drafts waiting for approval
      </h3>
      <span className="how-corner">
        <How k="agent_appraisal" />
      </span>
      {items.length === 0 ? (
        <p className="ai-muted">No AI appraisals are waiting for you.</p>
      ) : (
        <ol className="ai-queue">
          {items.slice(0, 4).map((d) => (
            <li key={d.id}>
              <span className="ai-rank">
                <ClipboardList size={13} />
              </span>
              <div>
                <strong>{d.stock}</strong>
                <small>
                  {d.offer ? money(d.offer.amount) : "No offer"}
                  {d.price?.interval &&
                    ` · range ${d.price.interval.map(money).join(" – ")}`}
                </small>
              </div>
              <Link
                className="ai-go"
                to={`/vehicles/${d.vehicle}#appraisal-decision`}
                aria-label={`Review the AI appraisal for ${d.stock}`}
              >
                <Check size={15} />
              </Link>
            </li>
          ))}
        </ol>
      )}
    </article>
  );
}

/** Work queue: capture tasks, for example from an AI appraisal with no confirmed reading. */
export function CaptureTasks({ api }: { api: Api }) {
  const q = useQuery({
    queryKey: ["tasks"],
    queryFn: () =>
      api<{
        items: { id: string; vehicle: string; stock: string; reason: string }[];
      }>("/tasks"),
  });
  const items = q.data?.items ?? [];
  if (!items.length) return null;
  return (
    <section className="card capture-tasks" data-testid="capture-tasks">
      <h2>Capture requested</h2>
      <ul>
        {items.map((t) => (
          <li key={t.id}>
            <Link to={`/vehicles/${t.vehicle}`}>{t.stock}</Link> · {t.reason}
          </li>
        ))}
      </ul>
    </section>
  );
}
