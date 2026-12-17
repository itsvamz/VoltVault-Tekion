import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { parseCsv } from "./Integrations";
import { PageBanner } from "./PageBanner";
import { Badge, date, money } from "./core";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Mode = "sandbox" | "shadow" | "write_back" | "pilot";

type Status = {
  connected: boolean;
  dealer: string;
  name?: string;
  mode?: Mode;
  modes?: Mode[];
  enabled?: boolean;
  timezone?: string;
  write_back?: string;
  event_delay_seconds?: number;
  events?: Record<string, number>;
  unmapped?: {
    id: string;
    event_type: string | null;
    record_ref: string | null;
    reason: string;
    created_at: string;
  }[];
  unmapped_count?: number;
  outbox?: {
    waiting: number;
    failed: number;
    held: number;
    shadow: number;
    sent: number;
    oldest_waiting_seconds: number | null;
  };
  outbox_items?: {
    id: string;
    stock: string;
    created_at: string;
    state?: string;
    attempts?: number;
    next_attempt_at?: string | null;
    reason?: string | null;
  }[];
  last_successful_sync?: string | null;
  model_versions?: Record<string, string>;
  alerts?: { id: string; kind: string; message: string; emailed: number }[];
  consent?: Record<string, { signed_date: string }>;
  candidates?: {
    id: string;
    vehicle: string;
    value: number;
    date: string;
    notes: string;
  }[];
  shadow?: {
    summary: {
      vehicles: number;
      with_offer: number;
      with_sale: number;
      compared: number;
      mean_sale_minus_ours: number | null;
      mean_sale_minus_dealer: number | null;
    };
    synthetic: boolean;
    label: string | null;
    evaluated: boolean;
  };
  apc: { configured: boolean; sandbox?: boolean };
};

type Run = {
  kind: "feed" | "csv";
  received: number;
  verified: number | null;
  duplicates: number;
  not_ev: number;
  stored: number;
  rejected: number;
  waiting: number;
  appraisals: number;
  clean_rows: Record<string, number>;
};

type Score = { error: number; coverage: number; width: number };

type Learned = {
  matched: number;
  learned_from: number;
  calibrated_on: number;
  held_out: number;
  real_cars: number;
  current: Score;
  challenger: Score;
  decision: string;
  checks: { text: string; ok: boolean }[];
};

type Step = {
  name: string;
  count: number | string;
  note: string;
  rejected?: number;
  action?: React.ReactNode;
};

type Sandbox = {
  name: string;
  learn?: { matched: number; result: Learned | null } | null; // null: the step is off
  last_run: Run | null;
  totals: {
    raw_events: number;
    passed: number;
    rejected: number;
    waiting: number;
    clean_rows: Record<string, number>;
    appraisals: number;
  } | null;
  cars: {
    stock: string;
    car: string;
    miles: number | null;
    starting_value: number | null;
    from: string;
    readings: number;
  }[];
  readings: {
    stock: string;
    car: string;
    value: number;
    date: string;
    method: string;
    true_test: boolean;
    repair_order: string | null;
    from: string;
  }[];
  notes: {
    id: string;
    stock: string;
    value: number;
    date: string;
    repair_order: string | null;
    note: string;
  }[];
  notes_waiting?: number;
  rejected: { record: string | null; type: string; reason: string }[];
  run?: Run;
};

const METHOD: Record<string, string> = {
  bms_estimate: "BMS estimate",
  measured_capacity: "Measured",
  independent_test: "Independent test",
  unknown: "Method not stated",
};

const n = (count: number, one: string, many = one + "s") =>
  `${count} ${count === 1 ? one : many}`;

function runLine(r: Run) {
  const parts =
    r.kind === "csv"
      ? [
          `${n(r.received, "row")} uploaded`,
          `${n(r.clean_rows.vehicles ?? 0, "new car")}`,
          `${r.rejected} rejected`,
        ]
      : [
          `${n(r.received, "record")} sent`,
          `${r.stored} stored`,
          `${n(r.duplicates, "duplicate")} dropped`,
          `${r.not_ev} not electric`,
          `${r.rejected} rejected`,
        ];
  return (
    parts.join(", ") +
    "." +
    (r.waiting ? ` ${r.waiting} still waiting: send again to finish them.` : "")
  );
}

const MODE_LABEL: Record<Mode, string> = {
  sandbox: "Sandbox",
  shadow: "Shadow",
  write_back: "Write-back",
  pilot: "Pilot",
};
const STATE_LABEL: Record<string, string> = {
  waiting: "Waiting to sync",
  failed: "Stopped retrying",
  held: "In outbox",
  shadow: "Not posted (shadow)",
  sent: "Sent",
};

const ago = (seconds: number | null | undefined) =>
  seconds == null
    ? "None waiting"
    : seconds < 60
      ? `${seconds} s`
      : `${Math.round(seconds / 60)} min`;

const signed = (n: number | null | undefined) =>
  n == null ? "Not yet evaluated" : (n >= 0 ? "+" : "−") + money(Math.abs(n));

/** The sandbox feed: send it, watch it go through each step, see what came out. */
const percent = (x: number) => `${Math.round(x * 100)}%`;

/** Step 7: the current model against a challenger that also learned from the sandbox's outcomes. */
function LearnCard({ r }: { r: Learned }) {
  const lines: [string, (s: Score) => string][] = [
    ["Average error", (s) => `${s.error.toFixed(2)} points`],
    ["True health inside the 80% range", (s) => percent(s.coverage)],
    ["Width of the range", (s) => `${s.width.toFixed(1)} points`],
  ];
  return (
    <section
      className="card tdi-learn"
      data-testid="learn-card"
      aria-labelledby="tdi-learn-title"
    >
      <div className="tdi-head">
        <h2 id="tdi-learn-title">What the Tekion data taught</h2>
        <Badge tone="amber">Synthetic</Badge>
      </div>
      <p className="muted">
        {r.matched} past trade-ins had an independent battery test later. We
        matched each test to our earlier prediction. A challenger learned from{" "}
        {r.learned_from} of these cars plus{" "}
        {r.real_cars.toLocaleString("en-US")} real ones, and {r.calibrated_on}{" "}
        more set its range. Both models were then scored on the {r.held_out}{" "}
        cars left out.
      </p>
      <table className="tbl tdi-table">
        <thead>
          <tr>
            <th>On {r.held_out} held-out synthetic cars</th>
            <th className="num">Current model</th>
            <th className="num">Challenger</th>
          </tr>
        </thead>
        <tbody>
          {lines.map(([name, show]) => (
            <tr key={name}>
              <td data-label="Measure">{name}</td>
              <td data-label="Current model" className="num">
                {show(r.current)}
              </td>
              <td data-label="Challenger" className="num">
                {show(r.challenger)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>
        Our rule says: <span data-testid="learn-decision">{r.decision}</span>
      </h3>
      <ul className="tdi-checks">
        {r.checks.map((c) => (
          <li key={c.text}>
            <strong>{c.ok ? "Pass" : "Fail"}</strong> {c.text}
          </li>
        ))}
      </ul>
      <p className="muted small">
        Every check must pass to promote. Made-up cars test the steps, not how
        accurate we are on real cars. Nothing here changes the live model or any
        offer.
      </p>
    </section>
  );
}

function SandboxFeed({ api }: { api: Api }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["tekion-sandbox"],
    queryFn: () => api<Sandbox>("/integrations/apc/sandbox"),
  });
  const [extras, setExtras] = useState(false);
  const [message, setMessage] = useState("");
  const [working, setWorking] = useState("");
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      api<Sandbox>("/integrations/apc/" + path, body),
    onSuccess: (r, v) => {
      qc.setQueryData(["tekion-sandbox"], r);
      setMessage(
        r.run
          ? runLine(r.run)
          : v.path.endsWith("/clear")
            ? "Sandbox data cleared."
            : v.path.endsWith("/learn")
              ? "Comparison finished. The live model has not changed."
              : "Reading confirmed. It now counts for this car.",
      );
    },
    onError: (e) => setMessage(String((e as Error).message || e)),
    onSettled: () => setWorking(""),
  });
  const run = (what: string, path: string, body: unknown = {}) => {
    setWorking(what);
    setMessage("");
    act.mutate({ path, body });
  };
  const upload = async (f: File) => {
    const rows = parseCsv(await f.text());
    if (rows.length)
      run("csv", "sandbox/csv", {
        rows: rows.slice(0, 5000),
        filename: f.name,
      });
    else setMessage("That file has no rows to import.");
  };
  const d = q.data;
  const t = d?.totals;
  const last = d?.last_run;
  const clean = Object.values(t?.clean_rows ?? {}).reduce((a, b) => a + b, 0);
  const busy = act.isPending;
  const learn = d?.learn;
  const steps: Step[] = [
    {
      name: "Tekion DMS",
      count: last?.received ?? 0,
      note: last?.kind === "csv" ? "rows uploaded" : "records sent",
    },
    {
      name: "Signed webhook",
      count: last ? (last.verified ?? "CSV") : 0,
      note:
        last?.kind === "csv" ? "a file needs no signature" : "signatures valid",
    },
    {
      name: "Raw events",
      count: t?.raw_events ?? 0,
      note: last
        ? `stored; ${n(last.duplicates, "duplicate")} dropped`
        : "stored",
    },
    {
      name: "Data checks",
      count: t?.passed ?? 0,
      note: "passed",
      rejected: t?.rejected ?? 0,
    },
    { name: "Clean tables", count: clean, note: "clean rows" },
    {
      name: "Appraisal back to Tekion",
      count: t?.appraisals ?? 0,
      note: "prepared, not posted",
    },
  ];
  if (learn)
    steps.push({
      name: "Learn",
      count: learn.result?.learned_from ?? 0,
      note: learn.matched
        ? `cars learned from; ${learn.matched} have a later test`
        : "cars learned from",
      action: (
        <button
          className="btn primary"
          disabled={busy || !learn.matched}
          onClick={() => run("learn", "sandbox/learn")}
        >
          {working === "learn" ? "Training…" : "Train on this Tekion data"}
        </button>
      ),
    });

  return (
    <div data-testid="tekion-sandbox">
      <section className="card tdi-start" aria-labelledby="tdi-start-title">
        <div className="tdi-head">
          <h2 id="tdi-start-title">{d?.name ?? "Tekion sandbox dealer"}</h2>
          <Badge tone="amber">Synthetic sandbox data</Badge>
        </div>
        <p className="muted">
          Made-up cars, kept apart from your own. Nothing here changes your
          inventory or figures.
        </p>
        <div className="tdi-actions">
          <div>
            <button
              className="btn primary"
              disabled={busy}
              onClick={() => run("feed", "sample-feed", { extras })}
            >
              {working === "feed" ? "Sending…" : "Send a sample Tekion feed"}
            </button>
            <label className="tdi-check">
              <input
                type="checkbox"
                checked={extras}
                disabled={busy}
                onChange={(e) => setExtras(e.target.checked)}
              />
              Include a duplicate and a bad record
            </label>
          </div>
          <div>
            <label
              className={"btn secondary tdi-file" + (busy ? " is-busy" : "")}
            >
              {working === "csv"
                ? "Uploading…"
                : "Upload a Tekion DMS export (CSV)"}
              <input
                type="file"
                accept=".csv,text/csv"
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) void upload(f);
                }}
              />
            </label>
            <a href="/api/integrations/apc/sandbox/sample.csv" download>
              Download sample CSV
            </a>
          </div>
          <div>
            <button
              className="btn secondary"
              disabled={busy || !t}
              onClick={() => run("clear", "sandbox/clear")}
            >
              Clear sandbox data
            </button>
          </div>
        </div>
        <p className="tdi-result" role="status">
          {message}
        </p>
        {q.isError && <p role="alert">{String((q.error as Error).message)}</p>}
      </section>

      <ol
        className={"tdi-steps" + (learn ? " has-learn" : "")}
        aria-label="Steps from Tekion to VoltVault"
      >
        {steps.map((s, i) => (
          <li key={s.name} className={s.rejected ? "has-rejected" : ""}>
            <span className="tdi-step-no">{i + 1}</span>
            <span className="tdi-step-name">{s.name}</span>
            <strong data-testid={`step-${i + 1}`}>{s.count}</strong>
            <small>{s.note}</small>
            {!!s.rejected && (
              <small className="tdi-rejected" data-testid="step-rejected">
                {s.rejected} rejected
              </small>
            )}
            {s.action}
          </li>
        ))}
      </ol>

      {learn?.result && <LearnCard r={learn.result} />}

      {!!t && (
        <div className="tdi-results">
          <section className="card" aria-labelledby="tdi-cars-title">
            <h2 id="tdi-cars-title">Cars received from Tekion</h2>
            {d!.cars.length ? (
              <table className="tbl tdi-table">
                <thead>
                  <tr>
                    <th>Car</th>
                    <th>Stock</th>
                    <th className="num">Miles</th>
                    <th className="num">Starting value</th>
                    <th className="num">Battery readings</th>
                    <th>Came from</th>
                  </tr>
                </thead>
                <tbody>
                  {d!.cars.map((c) => (
                    <tr key={c.stock}>
                      <td data-label="Car">{c.car}</td>
                      <td data-label="Stock">{c.stock}</td>
                      <td data-label="Miles" className="num">
                        {c.miles?.toLocaleString("en-US") ?? "Not given"}
                      </td>
                      <td data-label="Starting value" className="num">
                        {c.starting_value == null
                          ? "Not given"
                          : money(c.starting_value)}
                      </td>
                      <td data-label="Battery readings" className="num">
                        {c.readings}
                      </td>
                      <td data-label="Came from">{c.from}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>None yet.</p>
            )}
          </section>

          <section className="card" aria-labelledby="tdi-readings-title">
            <h2 id="tdi-readings-title">Battery readings</h2>
            <p className="muted small">
              Only measured and independent tests count as true tests. A BMS
              estimate is the car's own figure, so it never trains a model as
              the truth.
            </p>
            {d!.readings.length ? (
              <table className="tbl tdi-table">
                <thead>
                  <tr>
                    <th>Car</th>
                    <th className="num">Health</th>
                    <th>Method</th>
                    <th>True test</th>
                    <th>Date</th>
                    <th>Repair order</th>
                    <th>Read from</th>
                  </tr>
                </thead>
                <tbody>
                  {d!.readings.map((r, i) => (
                    <tr key={i}>
                      <td data-label="Car">
                        {r.car} <small>{r.stock}</small>
                      </td>
                      <td data-label="Health" className="num">
                        {r.value}%
                      </td>
                      <td data-label="Method">
                        <Badge tone={r.true_test ? "green" : "teal"}>
                          {METHOD[r.method] ?? r.method}
                        </Badge>
                      </td>
                      <td data-label="True test">
                        {r.true_test ? "Yes" : "No"}
                      </td>
                      <td data-label="Date">{date(r.date)}</td>
                      <td data-label="Repair order">
                        {r.repair_order ?? "None"}
                      </td>
                      <td data-label="Read from">{r.from}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>None yet.</p>
            )}
          </section>

          <section className="card" aria-labelledby="tdi-notes-title">
            <h2 id="tdi-notes-title">Readings found in technician notes</h2>
            <p className="muted small">
              A person must confirm each one before it counts.
              {(d!.notes_waiting ?? 0) > d!.notes.length &&
                ` Showing ${d!.notes.length} of ${d!.notes_waiting}.`}
            </p>
            {d!.notes.length ? (
              <table className="tbl tdi-table">
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th className="num">Health</th>
                    <th>Date</th>
                    <th>What the note says</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {d!.notes.map((c) => (
                    <tr key={c.id}>
                      <td data-label="Stock">{c.stock}</td>
                      <td data-label="Health" className="num">
                        {c.value}%
                      </td>
                      <td data-label="Date">{date(c.date)}</td>
                      <td data-label="Note" className="tdi-wrap">
                        {c.note} <small>{c.repair_order}</small>
                      </td>
                      <td data-label="Action">
                        <button
                          className="btn secondary"
                          disabled={busy}
                          aria-label={`Confirm ${c.value}% for ${c.stock}`}
                          onClick={() =>
                            run("confirm", `sandbox/notes/${c.id}/confirm`)
                          }
                        >
                          Confirm
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>None waiting.</p>
            )}
          </section>

          <section className="card" aria-labelledby="tdi-rejected-title">
            <h2 id="tdi-rejected-title">Rejected records and why</h2>
            {d!.rejected.length ? (
              <table className="tbl tdi-table">
                <thead>
                  <tr>
                    <th>Record</th>
                    <th>Why it was rejected</th>
                  </tr>
                </thead>
                <tbody>
                  {d!.rejected.map((r, i) => (
                    <tr key={i}>
                      <td data-label="Record">{r.record ?? r.type}</td>
                      <td data-label="Why" className="tdi-wrap">
                        {r.reason}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>None.</p>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

/** Tekion data integration (manager): the sandbox feed, then this dealer's rollout and controls. */
export function TekionSync({ api }: { api: Api }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["apc-status"],
    queryFn: () => api<Status>("/integrations/apc/status"),
    refetchInterval: 30000,
  });
  const [message, setMessage] = useState("");
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      api<Status>(path, body),
    onSuccess: (r, v) => {
      qc.setQueryData(["apc-status"], r);
      qc.invalidateQueries({ queryKey: ["tekion"] });
      if (v.path.endsWith("/process"))
        setMessage(
          `Processed ${(r as any).processed?.processed ?? 0} events. Outbox retried.`,
        );
      else setMessage("Saved.");
    },
    onError: (e) => setMessage(String((e as Error).message || e)),
  });
  const confirm = useMutation({
    mutationFn: (id: string) => api(`/capture-drafts/${id}/confirm`, {}),
    onSuccess: () => {
      setMessage("Reading confirmed and added to the assessment.");
      qc.invalidateQueries();
    },
    onError: (e) => setMessage(String((e as Error).message || e)),
  });
  const d = q.data;
  const run = (path: string, body: unknown = {}) =>
    act.mutate({ path: "/integrations/apc/" + path, body });

  return (
    <div className="page">
      <PageBanner label="Integrations" title="Tekion data integration">
        How Tekion data reaches VoltVault: events in, checks, clean tables,
        appraisals back.
      </PageBanner>
      <SandboxFeed api={api} />
      <h2 className="tdi-section">Rollout and controls</h2>
      <p className="muted tdi-section-note">
        For your own dealer: {d?.name ?? "loading"}.
      </p>
      {q.isError && <p role="alert">{String((q.error as Error).message)}</p>}
      {!d ? (
        !q.isError && <p aria-busy="true">Loading…</p>
      ) : !d.connected ? (
        <section className="card" aria-labelledby="apc-connect-title">
          <h2 id="apc-connect-title">Not connected</h2>
          <p>
            Connect this dealer to the APC sandbox to try the pipeline with
            synthetic data. Real Tekion access needs partner approval.
          </p>
          <button
            className="btn primary"
            disabled={act.isPending}
            onClick={() => run("connect", { mode: "sandbox" })}
          >
            Connect to the sandbox
          </button>
        </section>
      ) : (
        <div className="tdi-controls" data-testid="tekion-sync">
          <div>
            <section className="card" aria-labelledby="apc-dealer-title">
              <h2 id="apc-dealer-title">{d.name}</h2>
              <p className="badge-row">
                <Badge tone={d.enabled ? "green" : "red"}>
                  {d.enabled ? "On" : "Off"}
                </Badge>
                <Badge tone={d.mode === "shadow" ? "amber" : "teal"}>
                  {MODE_LABEL[d.mode!]}
                </Badge>
                {d.apc.sandbox && <Badge tone="amber">Synthetic sandbox</Badge>}
              </p>
              <p className="muted">{d.write_back}</p>
              <label>
                Rollout mode{" "}
                <select
                  value={d.mode}
                  disabled={act.isPending}
                  onChange={(e) => run("mode", { mode: e.target.value })}
                >
                  {d.modes!.map((m) => (
                    <option key={m} value={m}>
                      {MODE_LABEL[m]}
                    </option>
                  ))}
                </select>
              </label>
              <div className="tekion-actions">
                <button
                  className="btn primary"
                  disabled={act.isPending || !d.enabled}
                  onClick={() => run("process")}
                >
                  {act.isPending ? "Working…" : "Process now"}
                </button>
                <button
                  className="btn secondary"
                  disabled={act.isPending}
                  onClick={() => run("enabled", { enabled: !d.enabled })}
                >
                  {d.enabled ? "Turn off for this dealer" : "Turn back on"}
                </button>
              </div>
              <p className="muted small" aria-live="polite">
                {message}
              </p>
            </section>

            <section className="card" aria-labelledby="apc-shadow-title">
              <h2 id="apc-shadow-title">Shadow comparison</h2>
              {d.shadow?.label && <Badge tone="amber">{d.shadow.label}</Badge>}
              <p className="muted small">
                Our offer, the dealer's own appraisal and the later sale price
                for the same cars.
              </p>
              <div className="tdi-figures">
                <div>
                  <strong>{d.shadow?.summary.vehicles ?? 0}</strong>
                  <small>
                    cars compared ({d.shadow?.summary.with_sale ?? 0} sold
                    since)
                  </small>
                </div>
                <div>
                  <strong>
                    {signed(d.shadow?.summary.mean_sale_minus_ours)}
                  </strong>
                  <small>average sale price minus our offer</small>
                </div>
                <div>
                  <strong>
                    {signed(d.shadow?.summary.mean_sale_minus_dealer)}
                  </strong>
                  <small>average sale price minus the dealer's appraisal</small>
                </div>
              </div>
              <a
                className="btn secondary"
                href="/api/integrations/apc/shadow-report?download=1"
              >
                Download JSON
              </a>
            </section>

            <section className="card" aria-labelledby="apc-consent-title">
              <h2 id="apc-consent-title">Data use</h2>
              {(["own_use", "pooled_training"] as const).map((scope) => (
                <label key={scope} className="consent-row">
                  <input
                    type="checkbox"
                    checked={!!d.consent?.[scope]}
                    disabled={act.isPending}
                    onChange={(e) =>
                      run("consent", { scope, granted: e.target.checked })
                    }
                  />{" "}
                  {scope === "own_use"
                    ? "Use our data for our own pricing calibration"
                    : "Include our data in pooled model training"}
                </label>
              ))}
            </section>
          </div>
          <div>
            <section className="card" aria-labelledby="apc-health-title">
              <h2 id="apc-health-title">Sync health</h2>
              <div className="tdi-figures">
                <div>
                  <strong data-testid="event-delay">
                    {d.event_delay_seconds ? ago(d.event_delay_seconds) : "0 s"}
                  </strong>
                  <small>event delay (target under 5 min)</small>
                </div>
                <div>
                  <strong>
                    {(d.outbox?.waiting ?? 0) + (d.outbox?.failed ?? 0)}
                  </strong>
                  <small>
                    appraisals waiting to sync
                    {d.outbox?.oldest_waiting_seconds != null &&
                      ` (oldest ${ago(d.outbox.oldest_waiting_seconds)})`}
                  </small>
                </div>
                <div>
                  <strong>{d.unmapped_count}</strong>
                  <small>unmapped records</small>
                </div>
              </div>
              <p className="small">
                Last successful sync:{" "}
                {d.last_successful_sync
                  ? new Date(d.last_successful_sync).toLocaleString()
                  : "None yet"}
              </p>
              <p className="small muted">
                Events: {d.events?.done ?? 0} applied, {d.events?.stale ?? 0}{" "}
                older than what we have, {d.events?.pending ?? 0} pending,{" "}
                {d.events?.error ?? 0} unmapped.
              </p>
              <p className="small muted">
                Models in use:{" "}
                {Object.entries(d.model_versions ?? {})
                  .map(([k, v]) => `${k} ${v}`)
                  .join(", ")}
              </p>
              {d.alerts?.length ? (
                <ul className="alert-list" aria-label="Alerts">
                  {d.alerts.map((a) => (
                    <li key={a.id} role="status">
                      <Badge tone="red">Alert</Badge> {a.message}
                      {a.emailed ? " (emailed)" : ""}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="small">No alerts.</p>
              )}
            </section>

            <section className="card" aria-labelledby="apc-outbox-title">
              <h2 id="apc-outbox-title">Write-back outbox</h2>
              {d.outbox_items?.length ? (
                <div className="table-wrap">
                  <table className="tbl">
                    <thead>
                      <tr>
                        <th>Stock</th>
                        <th>Status</th>
                        <th>Tries</th>
                        <th>Queued</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {d.outbox_items.map((o) => (
                        <tr key={o.id}>
                          <td>{o.stock}</td>
                          <td title={o.reason ?? ""}>
                            {STATE_LABEL[o.state ?? "held"] ?? o.state}
                          </td>
                          <td>{o.attempts ?? 0}</td>
                          <td>{date(o.created_at)}</td>
                          <td>
                            {o.state === "failed" && (
                              <button
                                className="btn-minimal"
                                onClick={() => run(`outbox/${o.id}/retry`)}
                              >
                                Retry
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="muted">No appraisals sent yet.</p>
              )}
            </section>

            <section className="card" aria-labelledby="apc-unmapped-title">
              <h2 id="apc-unmapped-title">Unmapped records</h2>
              <p className="muted small">
                Records we could not map. They are never guessed.
              </p>
              {d.unmapped?.length ? (
                <ul className="dataset-list">
                  {d.unmapped.map((u) => (
                    <li key={u.id}>
                      <span>{u.reason}</span>
                      <small>
                        {u.event_type ?? "event"}
                        {u.record_ref ? `, ${u.record_ref}` : ""}
                      </small>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>None.</p>
              )}
            </section>

            <section className="card" aria-labelledby="apc-candidates-title">
              <h2 id="apc-candidates-title">Readings found in repair orders</h2>
              <p className="muted small">
                Read from technician notes. Each one needs a person to confirm
                it before it counts.
              </p>
              {d.candidates?.length ? (
                <ul className="dataset-list">
                  {d.candidates.map((c) => (
                    <li key={c.id}>
                      <span>
                        {c.value}% on {date(c.date)} ({c.vehicle})
                      </span>
                      <small>{c.notes}</small>
                      <button
                        className="btn secondary"
                        disabled={confirm.isPending}
                        onClick={() => confirm.mutate(c.id)}
                      >
                        Confirm reading
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>None waiting.</p>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
