import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { PageBanner } from "../PageBanner";
import { API_BASE, api, Badge, ErrorBox, friendlyError } from "../core";
import "./network.css";

type Example = {
  row: number;
  detail: string;
  [field: string]: string | number | null;
};
type Fault = {
  fault: string;
  injected: number;
  caught: number;
  missed: number;
};
type Scorecard = {
  faults: Fault[];
  injected: number;
  caught: number;
  missed: number;
  recall: number;
  precision: number;
  good_rows: number;
  good_rows_stopped: number;
  good_rows_changed: number;
};
type Run = {
  run_id: string;
  filename?: string;
  status: "waiting" | "running" | "done" | "repeat" | "stopped" | "failed";
  stage: string;
  synthetic: boolean;
  rows_in: number;
  rows_clean: number;
  duplicates: number;
  unit_fixes: number;
  quarantined: Record<string, number>;
  cars_scored: number;
  report: {
    seconds?: number;
    rows_per_second?: number;
    not_ev?: number;
    readings?: number;
    readings_added?: number;
    shared?: number;
    reordered?: number;
    scorecard?: Scorecard | null;
    problem?: {
      code: string;
      message: string;
      columns?: {
        missing: string[];
        unknown: string[];
        likely: Record<string, string>;
      };
    };
  };
  examples?: Record<string, Example[]>;
};

const STEPS: [string, string][] = [
  ["download", "Read the file"],
  ["checks", "Check every row"],
  ["clean_files", "Store clean rows"],
  ["cars", "Update and score cars"],
  ["scorecard", "Write the report"],
];
const REASON: Record<string, string> = {
  missing_field: "A required field is empty",
  wrong_dealer: "Not a dealer of this group",
  bad_vin: "The VIN is not valid",
  bad_type: "A value has the wrong type",
  future_date: "The date is in the future",
  date_order: "Closed before it was opened",
  odometer_range: "The odometer cannot be right",
  charge_not_health: "Charge level, not battery health",
  health_range: "Health outside the possible range",
  odometer_drop: "The odometer went down",
  health_jump: "Health moved too far too fast",
  untrusted_dealer: "Most of this dealer's rows are wrong",
};
const FAULT: Record<string, string> = {
  charge_as_health: "Charge sent as health",
  duplicate: "Duplicate rows",
  junk_dealer: "A dealer sending junk",
  km_as_miles: "Kilometres sent as miles",
  missing_vin: "Missing VIN",
  out_of_order: "Rows out of order",
};
const n = (x: number | null | undefined) => (x ?? 0).toLocaleString("en-US");
const pct = (x: number) => (x * 100).toFixed(1) + "%";

/** Data Drop (manager): load a dealer's whole Tekion service export and see what happened to it. */
export function DataDrop() {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [run, setRun] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [over, setOver] = useState(false);
  const samples = useQuery({
    queryKey: ["ingest-samples"],
    queryFn: () =>
      api<{ items: { name: string; label: string }[] }>("/ingest/samples"),
    retry: false,
  });
  const status = useQuery({
    queryKey: ["ingest-run", run],
    queryFn: () => api<Run>("/battery-network/runs/" + run),
    enabled: !!run,
    refetchInterval: (q) =>
      !q.state.data || ["waiting", "running"].includes(q.state.data.status)
        ? 700
        : false,
  });

  async function load(begin: () => Promise<string>) {
    setError("");
    setRun("");
    try {
      const id = await begin();
      setBusy("Loading");
      setRun(id);
      await api("/ingest/run", { run_id: id });
      await qc.invalidateQueries({ queryKey: ["ingest-run", id] });
    } catch (e) {
      setError(friendlyError(e));
    }
    setBusy("");
  }
  const sample = (name: string) =>
    load(async () => {
      setBusy("Loading");
      return (await api<{ run_id: string }>("/ingest/sample", { name })).run_id;
    });
  const file = (f?: File) =>
    f &&
    load(async () => {
      setBusy(`Uploading ${f.name}`);
      const s = await api<{ run_id: string; put_url: string }>(
        "/ingest/start",
        { filename: f.name, size: f.size },
      );
      const own = s.put_url.startsWith("/");
      const r = await fetch(own ? API_BASE + s.put_url : s.put_url, {
        method: "PUT",
        body: f,
        credentials: own ? "include" : "omit",
      });
      if (!r.ok) throw Error("The upload did not finish. Try again.");
      return s.run_id;
    });

  return (
    <div className="page net-page">
      <PageBanner label="Battery Network" title="Data Drop">
        Load a dealer's whole Tekion service history in one go. Every row is
        checked before it counts.
      </PageBanner>
      <section className="card" aria-labelledby="drop-title">
        <h2 id="drop-title">Load an export</h2>
        <div
          className={"net-drop" + (over ? " over" : "")}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            if (!busy) file(e.dataTransfer.files[0]);
          }}
        >
          <p>Drop a Tekion repair order export here, as CSV or Parquet.</p>
          <input
            ref={input}
            type="file"
            hidden
            accept=".csv,.gz,.parquet"
            aria-label="Export file"
            onChange={(e) => {
              file(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <button
            className="btn secondary"
            disabled={!!busy}
            onClick={() => input.current?.click()}
          >
            Choose a file
          </button>
        </div>
        {!!samples.data?.items.length && (
          <>
            <p className="net-note">
              No export to hand? These files are synthetic: made-up dealers,
              cars and faults.
            </p>
            <div className="net-actions">
              {samples.data.items.map((s, i) => (
                <button
                  key={s.name}
                  className={"btn " + (i ? "secondary" : "primary")}
                  disabled={!!busy}
                  onClick={() => sample(s.name)}
                >
                  {s.name === "export" ? "Use sample Tekion export" : s.label}
                </button>
              ))}
            </div>
          </>
        )}
        {samples.isError && <ErrorBox error={friendlyError(samples.error)} />}
        <p role="status" className="net-note">
          {busy && busy + "…"}
        </p>
        <ErrorBox error={error} />
      </section>
      {status.data && <Report r={status.data} />}
    </div>
  );
}

function Report({ r }: { r: Run }) {
  const going = r.status === "waiting" || r.status === "running";
  const at = STEPS.findIndex(([s]) => s === r.stage);
  const problem = r.report.problem;
  const held = Object.entries(r.quarantined).sort((a, b) => b[1] - a[1]);
  const card = r.report.scorecard;
  if (going)
    return (
      <section className="card" aria-labelledby="progress-title">
        <h2 id="progress-title">Loading</h2>
        <ol className="net-steps">
          {STEPS.map(([s, label], i) => (
            <li
              key={s}
              className={i < at ? "done" : i === at ? "now" : ""}
              aria-current={i === at ? "step" : undefined}
            >
              {label}
            </li>
          ))}
        </ol>
      </section>
    );
  if (problem)
    return (
      <section className="card" data-testid="run-report" aria-labelledby="stop">
        <h2 id="stop">
          Nothing was loaded <Badge tone="red">Stopped</Badge>
        </h2>
        <p>{problem.message}.</p>
        {problem.columns && (
          <div className="net-scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Column we need</th>
                  <th>Closest column in the file</th>
                </tr>
              </thead>
              <tbody>
                {problem.columns.missing.map((c) => (
                  <tr key={c}>
                    <td>{c}</td>
                    <td>{problem.columns!.likely[c] ?? "None found"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="net-note">
              We do not guess. A person confirms the new name, then the file is
              loaded again.
            </p>
          </div>
        )}
      </section>
    );
  if (r.status === "repeat")
    return (
      <section className="card" data-testid="run-report" aria-labelledby="rep">
        <h2 id="rep">
          This file was already loaded <Badge>Nothing added</Badge>
        </h2>
        <p>The same file never counts twice.</p>
      </section>
    );
  return (
    <div data-testid="run-report">
      <section className="card" aria-labelledby="report-title">
        <h2 id="report-title">
          Run report {r.synthetic && <Badge tone="amber">Synthetic data</Badge>}
        </h2>
        <div className="net-stats">
          <Stat v={n(r.rows_in)} t="rows in" />
          <Stat v={`${r.report.seconds} s`} t="from bucket to scored cars" />
          <Stat v={n(r.report.rows_per_second)} t="rows a second" />
          <Stat v={n(r.cars_scored)} t="cars scored" />
          <Stat v={n(r.report.readings_added)} t="new battery readings" />
          <Stat v={n(r.duplicates)} t="duplicates removed" />
          <Stat v={n(r.unit_fixes)} t="km and mile mix-ups fixed" />
          <Stat v={n(r.report.shared)} t="readings shared with the network" />
        </div>
        <p className="net-note">
          {n(r.report.not_ev)} rows were petrol, diesel or hybrid cars and were
          skipped. Customer names and phone numbers are dropped on the way in.
        </p>
      </section>
      <div className={card ? "net-pair" : undefined}>
        <section className="card" aria-labelledby="held-title">
          <h2 id="held-title">
            Rows held back: {n(held.reduce((a, [, c]) => a + c, 0))}
          </h2>
          {held.map(([reason, count]) => (
            <details key={reason}>
              <summary>
                {REASON[reason] ?? reason}: <strong>{n(count)}</strong>
              </summary>
              <div
                className="net-scroll"
                tabIndex={0}
                role="group"
                aria-label={`Examples: ${REASON[reason] ?? reason}`}
              >
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Row</th>
                      <th>Why it was held</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(r.examples?.[reason] ?? []).slice(0, 5).map((e) => (
                      <tr key={e.row}>
                        <td>{n(e.row)}</td>
                        <td>{e.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          ))}
          {!held.length && <p>None.</p>}
        </section>
        {card && (
          <section className="card" aria-labelledby="card-title">
            <h2 id="card-title">
              Fault check <Badge tone="amber">Synthetic</Badge>
            </h2>
            <p>
              We put {n(card.injected)} faults in this file on purpose. The
              checks caught {n(card.caught)} ({pct(card.recall)}) and missed{" "}
              {n(card.missed)}.
            </p>
            <FaultTable faults={card.faults} />
            <p className="net-note">
              Of {n(card.good_rows)} good rows, {n(card.good_rows_stopped)} held
              by mistake and {n(card.good_rows_changed)} changed by mistake.
            </p>
          </section>
        )}
      </div>
    </div>
  );
}

export function Stat({ v, t }: { v: string; t: string }) {
  return (
    <div>
      <strong>{v}</strong>
      <small>{t}</small>
    </div>
  );
}

export function FaultTable({ faults }: { faults: Fault[] }) {
  return (
    <div className="net-scroll">
      <table className="tbl">
        <thead>
          <tr>
            <th>Fault</th>
            <th className="num">Put in</th>
            <th className="num">Caught</th>
            <th className="num">Missed</th>
          </tr>
        </thead>
        <tbody>
          {faults.map((f) => (
            <tr key={f.fault}>
              <td>{FAULT[f.fault] ?? f.fault}</td>
              <td className="num">{n(f.injected)}</td>
              <td className="num">{n(f.caught)}</td>
              <td className="num">{n(f.missed)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
