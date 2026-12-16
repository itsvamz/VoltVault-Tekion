import { Fragment, type ReactNode } from "react";
import {
  BadgeDollarSign,
  BatteryCharging,
  Camera,
  ClipboardCheck,
  FileText,
  Hourglass,
  Lock,
  Scale,
  Search,
  ShieldCheck,
  Split,
  UserCheck,
} from "lucide-react";
import * as F from "./facts";
import type { Metric, Registry, RegistryModel } from "./TechPlan";

/** The visual half of the Technology page: one screen per question, charts before words.
 * Model figures come from the registry; the fixed ones come from facts.ts. */

export function Panel({
  title,
  note,
  wide,
  children,
}: {
  title: string;
  note?: ReactNode;
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <section className={"tb-panel" + (wide ? " wide" : "")}>
      <h3>{title}</h3>
      {children}
      {note && <p className="tb-note">{note}</p>}
    </section>
  );
}

const model = (reg: Registry | undefined, id: string) =>
  reg?.models.find((m) => m.id === id);

type Bar = { label: string; value: number; used?: boolean };

/** Horizontal bars on one shared scale. The model in use is the only bright one. */
function Bars({ rows, max, unit }: { rows: Bar[]; max: number; unit: string }) {
  return (
    <ul className="tb-bars">
      {rows.map((r) => (
        <li key={r.label} className={r.used ? "used" : undefined}>
          <span>
            {r.label}
            {r.used && <em>In use</em>}
          </span>
          <i aria-hidden="true">
            <b style={{ width: `${(r.value / max) * 100}%` }} />
          </i>
          <strong>
            {r.value.toFixed(2)}
            <small className="sr-only"> {unit}</small>
          </strong>
        </li>
      ))}
    </ul>
  );
}

/** Half-circle gauge with a tick at the target. */
function Gauge({
  value,
  target,
  label,
}: {
  value: number;
  target?: number;
  label: string;
}) {
  const at = (pct: number, r: number) => {
    const a = Math.PI * (1 - pct / 100);
    return [100 + r * Math.cos(a), 100 - r * Math.sin(a)];
  };
  const [x, y] = at(Math.max(value, 0.01), 80);
  const tick = target != null ? [at(target, 66), at(target, 94)] : null;
  return (
    <svg
      className="tb-gauge"
      viewBox="0 0 200 118"
      role="img"
      aria-label={`${label}${target != null ? `, target ${target}%` : ""}`}
    >
      <path d="M20 100A80 80 0 0 1 180 100" className="track" />
      {value > 0 && (
        <path d={`M20 100A80 80 0 0 1 ${x} ${y}`} className="fill" />
      )}
      {tick && (
        <line
          x1={tick[0][0]}
          y1={tick[0][1]}
          x2={tick[1][0]}
          y2={tick[1][1]}
          className="tick"
        />
      )}
      <text x="100" y="96" textAnchor="middle">
        {label}
      </text>
    </svg>
  );
}

function Steps({ items }: { items: string[] }) {
  return (
    <ol className="tb-steps">
      {items.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ol>
  );
}

/** Coverage by car age as a heatmap: green is on target, amber is below it. */
function AgeHeat({ h, r }: { h: RegistryModel; r: RegistryModel }) {
  const groups = h.held_out!.by_age_group;
  const cell = (x: number) => {
    const p = Math.round(x * 100);
    return <td className={p >= F.RANGE_TARGET_PCT - 2 ? "ok" : "low"}>{p}%</td>;
  };
  return (
    <table className="tb-heat">
      <thead>
        <tr>
          <td />
          {groups.map((g, i) => (
            <th scope="col" key={g.from_years}>
              {groups[i + 1]
                ? `${g.from_years}–${groups[i + 1].from_years} yrs`
                : `${g.from_years}+ yrs`}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">No reading</th>
          {groups.map((g) => (
            <Fragment key={g.from_years}>{cell(g.coverage)}</Fragment>
          ))}
        </tr>
        <tr>
          <th scope="row">With reading</th>
          {r.held_out!.by_age_group.map((g) => (
            <Fragment key={g.from_years}>{cell(g.coverage)}</Fragment>
          ))}
        </tr>
      </tbody>
    </table>
  );
}

/** One dot per test car: filled when the real result fell inside the predicted range. */
function Dots({ m, rows, label }: { m: Metric; rows: number; label: string }) {
  const n = m.inside ?? 0;
  return (
    <div className="tb-dots">
      <span>{label}</span>
      <div aria-hidden="true">
        {Array.from({ length: rows }, (_, i) => (
          <i key={i} className={i < n ? "on" : ""} />
        ))}
      </div>
      <strong>
        {n} of {rows}
      </strong>
    </div>
  );
}

const baseline = (m: RegistryModel | undefined, key: string) =>
  m?.baselines.find((b) => b.model === key);

function HealthBoard({ reg }: { reg?: Registry }) {
  const h = model(reg, "H");
  const r = model(reg, "reading_correction");
  if (!h?.held_out || !r?.held_out) return null;
  const err = (id: string) => model(reg, id)?.held_out?.mean_abs_error;
  const old = baseline(h, "fleet_average")?.mean_abs_error;
  const without: Bar[] = [
    ...(old ? [{ label: "Simple fleet average", value: old }] : []),
    { label: "Our model", value: h.held_out.mean_abs_error, used: true },
    ...(err("H-lgbm") ? [{ label: "LightGBM", value: err("H-lgbm")! }] : []),
  ];
  const withReading: Bar[] = [
    { label: "Our model", value: r.held_out.mean_abs_error, used: true },
    ...(err("H-lgbm-reading")
      ? [{ label: "LightGBM", value: err("H-lgbm-reading")! }]
      : []),
  ];
  return (
    <>
      <Panel title="How it works">
        <Steps
          items={[
            "Age, mileage and pack size give a first estimate.",
            "The car's own battery reading corrects it.",
            "You get a range, not a single guess.",
          ]}
        />
        <dl className="tb-stats tb-cars">
          <div>
            <dt>{F.MODEL_CARS.toLocaleString("en-US")}</dt>
            <dd>real used EVs with an independent battery test</dd>
          </div>
          <div>
            <dt>{F.HELD_OUT_CARS}</dt>
            <dd>of them kept hidden, only for testing</dd>
          </div>
        </dl>
      </Panel>
      <Panel
        title="How far off is it?"
        note="LightGBM has a lower error, but its ranges were less dependable in cross-checks, so it did not replace our model."
      >
        <p className="tb-sub">
          Average miss in health points. Shorter is better.
        </p>
        <h4>Without a battery reading</h4>
        <Bars rows={without} max={4} unit="points" />
        <h4>With the car's reading</h4>
        <Bars rows={withReading} max={4} unit="points" />
      </Panel>
      <Panel
        title="Can you trust the range?"
        note={`Amber is below target. With a reading the range is tighter but holds ${Math.round(r.held_out.coverage * 100)}% of cars, below the 80% target. Test cars are European.`}
      >
        <p className="tb-sub">
          How often the real health fell inside our 80% range.
        </p>
        <Gauge
          value={Math.round(h.held_out.coverage * 100)}
          target={F.RANGE_TARGET_PCT}
          label={`${Math.round(h.held_out.coverage * 100)}%`}
        />
        <AgeHeat h={h} r={r} />
      </Panel>
    </>
  );
}

function LifeBoard({ reg }: { reg?: Registry }) {
  const l = model(reg, "L");
  const k = model(reg, "L-kalman");
  if (!l?.held_out) return null;
  const rows: Bar[] = [
    {
      label: "Bayesian forecast",
      value: l.held_out.mean_abs_error,
      used: true,
    },
    ...[
      ["fleet_slope", "Fleet average ageing"],
      ["model_l", "Trained life model"],
      ["car_line", "Straight line per car"],
    ].flatMap(([key, label]) => {
      const b = baseline(l, key);
      return b ? [{ label, value: b.mean_abs_error }] : [];
    }),
  ];
  const n = l.held_out.rows ?? 9;
  return (
    <>
      <Panel title="How it works">
        <Steps
          items={[
            "Start from how a car of this age and mileage usually ages.",
            "Each new reading bends the line towards this car.",
            "Read off when the line reaches 80% and 70%.",
          ]}
        />
        <dl className="tb-facts">
          <div>
            <dt>You get</dt>
            <dd>Years and miles left, as a range</dd>
          </div>
          <div>
            <dt>Tested on</dt>
            <dd>{n} fleet cars in Germany</dd>
          </div>
        </dl>
      </Panel>
      <Panel
        title="How far off is it?"
        note="We trained a more complex life model too. It missed by more, so the forecast stays."
      >
        <p className="tb-sub">
          Average miss in health points on each car's last, hidden test.
        </p>
        <Bars rows={rows} max={8} unit="points" />
      </Panel>
      <Panel
        title="Can you trust the range?"
        note={`Early evidence. ${n} cars is too few, and the range looks too narrow. More repeat tests will settle it.`}
      >
        <p className="tb-sub">One dot per car. Filled: inside the 80% range.</p>
        <Dots m={l.held_out} rows={n} label="Bayesian forecast (in use)" />
        {k?.held_out && (
          <Dots m={k.held_out} rows={n} label="Trained life model" />
        )}
      </Panel>
    </>
  );
}

/** "Model P: 12 of 300 measured trade-ins" in the registry note gives live progress. */
export function saleProgress(reg?: Registry) {
  const note = model(reg, "P-hedonic")?.note ?? "";
  const m = note.match(/(\d+) of (\d+) measured trade-ins/);
  return m ? { have: Number(m[1]), need: Number(m[2]) } : null;
}

function PriceBoard({ reg }: { reg?: Registry }) {
  const p = saleProgress(reg);
  const perPoint = (F.EXAMPLE_PACK_KWH * F.PACK_COST_PER_KWH) / 100;
  return (
    <>
      <Panel title="How it works">
        <Steps
          items={[
            "Start from the dealer's own appraisal.",
            "Compare this battery with a typical one, three years ahead.",
            "Add or subtract the value of that difference.",
          ]}
        />
        <dl className="tb-facts">
          <div>
            <dt>You get</dt>
            <dd>An offer range with its reason</dd>
          </div>
          <div>
            <dt>Limit</dt>
            <dd>The dealer sets a maximum adjustment</dd>
          </div>
        </dl>
      </Panel>
      <Panel
        title="What is one health point worth?"
        note="Pack size from EPA. Pack price from the BloombergNEF 2025 survey; dealers can enter their own."
      >
        <p className="tb-sub">Example: a Chevrolet Bolt EV.</p>
        <div className="tb-formula">
          <div>
            <strong>{F.EXAMPLE_PACK_KWH} kWh</strong>
            <span>battery pack</span>
          </div>
          <b>×</b>
          <div>
            <strong>${F.PACK_COST_PER_KWH}</strong>
            <span>per kWh</span>
          </div>
          <b>÷</b>
          <div>
            <strong>100</strong>
            <span>points</span>
          </div>
        </div>
        <p className="tb-result">
          <strong>${perPoint.toFixed(0)}</strong> per health point
        </p>
      </Panel>
      <Panel
        title="Learning from real sales"
        note="No public data links used-EV prices to measured battery health. Dealer sales will."
      >
        <p className="tb-sub">
          Trade-ins with measured health, needed to train a price model.
        </p>
        <Gauge
          value={p ? (p.have / p.need) * 100 : 0}
          label={p ? `${p.have} of ${p.need}` : "No data"}
        />
        <p className="tb-center">
          Until then, a clear pricing rule sets the offer.
        </p>
      </Panel>
    </>
  );
}

const AGENT_STEPS: [typeof Camera, string, string, "data" | "model" | "you"][] =
  [
    [Search, "Gather", "Car record and readings", "data"],
    [Camera, "Read", "Diagnostic screen photo", "data"],
    [BatteryCharging, "Health", "Health model", "model"],
    [Hourglass, "Life", "Forecast", "model"],
    [BadgeDollarSign, "Price", "Pricing rule", "model"],
    [FileText, "Explain", "Reason in words", "model"],
    [UserCheck, "Approve", "Manager decides", "you"],
    [ClipboardCheck, "Send", "To the Tekion outbox", "data"],
  ];

function AgentBoard() {
  return (
    <>
      <Panel title="One click, eight steps, one human decision" wide>
        <ol className="tb-agent">
          {AGENT_STEPS.map(([Icon, name, text, kind]) => (
            <li key={name} className={kind}>
              <i aria-hidden="true">
                <Icon size={18} />
              </i>
              <strong>{name}</strong>
              <span>{text}</span>
            </li>
          ))}
        </ol>
      </Panel>
      <Panel title="It cannot invent a number">
        <p className="tb-big-line">
          Every figure in the explanation must match a model's output. If one
          does not, a fixed template is used instead.
        </p>
      </Panel>
      <Panel title="It cannot act alone">
        <p className="tb-big-line">
          It stops and waits. The manager can approve, edit or reject, and the
          wait survives a restart.
        </p>
      </Panel>
      <Panel title="It asks when unsure">
        <p className="tb-big-line">
          With no confirmed battery reading it makes no offer. It asks a
          technician to capture one.
        </p>
      </Panel>
    </>
  );
}

export function PillarBoard({ id, reg }: { id: string; reg?: Registry }) {
  return (
    <div className="tb-grid">
      {id === "H" ? (
        <HealthBoard reg={reg} />
      ) : id === "L" ? (
        <LifeBoard reg={reg} />
      ) : id === "P" ? (
        <PriceBoard reg={reg} />
      ) : (
        <AgentBoard />
      )}
    </div>
  );
}

/** The headline each question tile shows. */
export function headline(
  id: string,
  reg?: Registry,
): { value: string; text: string; tag: string } {
  if (id === "H") {
    const e = model(reg, "reading_correction")?.held_out?.mean_abs_error;
    return {
      value: e ? `±${e.toFixed(1)} pts` : "…",
      text: "average miss with a reading",
      tag: "Trained model",
    };
  }
  if (id === "L") {
    const m = model(reg, "L")?.held_out;
    return {
      value: m ? `±${m.mean_abs_error.toFixed(1)} pts` : "…",
      text: m ? `average miss on ${m.rows} cars` : "",
      tag: "Early evidence",
    };
  }
  if (id === "P")
    return {
      value: `$${((F.EXAMPLE_PACK_KWH * F.PACK_COST_PER_KWH) / 100).toFixed(0)}`,
      text: "per health point, Bolt EV",
      tag: "Pricing rule",
    };
  return {
    value: "8 steps",
    text: "then a person approves",
    tag: "AI agent",
  };
}

/** The whole product in one line. */
export function FlowStrip() {
  const steps: [typeof Camera, string, string][] = [
    [Camera, "Capture", "Reading or photo"],
    [BatteryCharging, "Health", "How good is it now?"],
    [Hourglass, "Life", "How long will it last?"],
    [BadgeDollarSign, "Price", "What is it worth?"],
    [UserCheck, "Approve", "A manager decides"],
    [FileText, "Report", "Proof for the buyer"],
  ];
  return (
    <ol className="tb-flow" aria-label="How VoltVault works">
      {steps.map(([Icon, name, text]) => (
        <li key={name}>
          <i aria-hidden="true">
            <Icon size={18} />
          </i>
          <div>
            <strong>{name}</strong>
            <span>{text}</span>
          </div>
        </li>
      ))}
    </ol>
  );
}

const TRUST: [typeof Camera, string, string][] = [
  [Split, "Tested on unseen cars", "Test cars never appear in training."],
  [
    Scale,
    "A new model must earn its place",
    "At least 5% less error, with ranges just as dependable.",
  ],
  [
    ShieldCheck,
    "Failures stay on this page",
    "Models that lost are listed with their scores.",
  ],
  [
    Lock,
    "Nothing leaks to buyers",
    "Reports hide the full VIN and all internal prices.",
  ],
];

export function TrustRow() {
  return (
    <ul className="tb-trust">
      {TRUST.map(([Icon, t, d]) => (
        <li key={t}>
          <Icon size={18} aria-hidden="true" />
          <div>
            <strong>{t}</strong>
            <span>{d}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Build progress as one segmented bar, with what is blocked spelled out. */
export function BuildProgress({
  steps,
}: {
  steps: { task: string; state: "done" | "planned" | "waits" }[];
}) {
  const count = (s: string) => steps.filter((x) => x.state === s).length;
  const order = ["done", "planned", "waits"];
  const sorted = [...steps].sort(
    (a, b) => order.indexOf(a.state) - order.indexOf(b.state),
  );
  return (
    <>
      <div className="tb-progress" aria-hidden="true">
        {sorted.map((s) => (
          <i key={s.task} className={s.state} title={s.task} />
        ))}
      </div>
      <ul className="tb-legend">
        <li>
          <i className="done" /> <strong>{count("done")}</strong> done
        </li>
        <li>
          <i className="planned" /> <strong>{count("planned")}</strong> planned
        </li>
        <li>
          <i className="waits" /> <strong>{count("waits")}</strong> waiting on
          Tekion access
        </li>
      </ul>
    </>
  );
}

export function TekionLoop() {
  const nodes: [string, string][] = [
    ["Tekion", "Deals, repair orders, stock"],
    ["VoltVault", "Health, life and price"],
    ["Manager", "Approves the offer"],
    ["Tekion", "Offer goes back"],
    ["Sale result", "Teaches the price model"],
  ];
  return (
    <ol className="tb-loop">
      {nodes.map(([t, d], i) => (
        <li key={i}>
          <strong>{t}</strong>
          <span>{d}</span>
        </li>
      ))}
    </ol>
  );
}
