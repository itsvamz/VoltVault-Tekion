import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type KeyboardEvent,
  lazy,
  Suspense,
} from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BadgeDollarSign,
  BatteryCharging,
  Bot,
  Car,
  ChevronRight,
  ExternalLink,
  Hourglass,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import * as F from "./facts";
import { HeroPack } from "./HeroBattery";
import { PageBanner } from "./PageBanner";
import { TechVisual } from "./TechVisual";

// Loaded on its own, because the chart library is large.
const RealCarsCurve = lazy(() => import("./network/LearningCurve"));

/** docs/TECH_PLAN.md as a page. Model status, training data, domain and held-out
 * numbers come from GET /api/public/model-registry; the rest mirrors the plan's text. */

type Metric = {
  inside?: number;
  rows?: number;
  coverage_wilson?: number[] | null;
  mean_abs_error: number;
  mean_abs_error_ci: number[] | null;
  coverage: number;
  coverage_ci: number[] | null;
  mean_width: number;
  mean_width_ci: number[] | null;
};
type RegistryModel = {
  id: string;
  name: string;
  role: string;
  version: string;
  status: "in_use" | "challenger" | "retired" | "research";
  method: string;
  training: { datasets: string[]; cars?: number; note?: string };
  domain: Record<string, unknown>;
  /** A result that is not in health points, so it cannot sit in held_out. */
  tested?: string;
  held_out:
    | (Metric & {
        label: string;
        kind: string;
        sample?: string;
        by_age_group: {
          from_years: number;
          cars: number;
          coverage: number;
          coverage_ci: number[] | null;
        }[];
      })
    | null;
  baselines: (Metric & { model: string; label: string; in_use: boolean })[];
  planned?: string;
  watch?: string;
  note?: string;
};
export type Registry = {
  as_of: string;
  models: RegistryModel[];
  us_validation?: { label: string; locked: boolean; note: string };
};

type Ref = { label: string; url: string };
const LINKS = {
  lightgbm: { label: "LightGBM", url: "https://github.com/microsoft/LightGBM" },
  mapie: {
    label: "MAPIE",
    url: "https://github.com/scikit-learn-contrib/MAPIE",
  },
  pymc: { label: "PyMC", url: "https://github.com/pymc-devs/pymc" },
  okf: {
    label: "OKF",
    url: "https://pypi.org/project/Optimized-Kalman-Filter",
  },
  statsmodels: {
    label: "statsmodels",
    url: "https://github.com/statsmodels/statsmodels",
  },
  langgraph: {
    label: "LangGraph",
    url: "https://github.com/langchain-ai/langgraph",
  },
  langchain: {
    label: "LangChain",
    url: "https://github.com/langchain-ai/langchain",
  },
  ollama: { label: "Ollama", url: "https://github.com/ollama/ollama" },
  tesseract: {
    label: "Tesseract.js",
    url: "https://github.com/naptha/tesseract.js",
  },
  pinn: { label: "PINN4SOH", url: "https://github.com/wang-fujin/PINN4SOH" },
} satisfies Record<string, Ref>;

const DATASET_NAMES: Record<string, Ref> = {
  "zenodo-22643868": {
    label: `Used-EV health tests, ${F.MODEL_CARS.toLocaleString("en-US")} cars (Zenodo, CC BY 4.0)`,
    url: "https://doi.org/10.5281/zenodo.22643868",
  },
  "bev-commercial-fleets": {
    label: "Fleet capacity tests (RWTH Aachen, CC BY 4.0)",
    url: "https://doi.org/10.18154/RWTH-2024-01907",
  },
  "autoscout24-2025-11": {
    label: "AutoScout24 adverts, 2025 (Kaggle, MIT as stated by the uploader)",
    url: "https://www.kaggle.com/datasets/clkmuhammed/autoscout24-car-listings-dataset",
  },
  "germany-used-cars-2023": {
    label:
      "AutoScout24 Germany adverts, 2023 (Kaggle, CC0 as stated by the uploader)",
    url: "https://www.kaggle.com/datasets/wspirat/germany-used-cars-dataset-2023",
  },
};

type Pillar = {
  id: "H" | "L" | "P" | "agent";
  icon: typeof BatteryCharging;
  name: string;
  ask: string;
  model: string;
  output: string;
  inputs: [string, string, string][];
  stack: Ref[];
  ship: string[];
  why?: string;
};

const PILLARS: Pillar[] = [
  {
    id: "H",
    icon: BatteryCharging,
    name: "Battery health",
    ask: "How healthy is the battery today?",
    model:
      "H: linear health model; quantile LightGBM and hierarchical Bayesian tested against it",
    output: "Health % with an 80% range (90% for pricing)",
    inputs: [
      ["Age, odometer", "VIN decode, dealer record", "Yes"],
      [
        "Make, model, pack kWh, chemistry (NMC or LFP)",
        "NHTSA vPIC, EPA",
        "Yes",
      ],
      [
        "Dashboard (BMS) health reading",
        "Photo or OBD tool, read by OCR",
        "Optional",
      ],
      ["Diagnostic capacity test", "Tekion service", "Optional; also a label"],
      ["Climate region", "ZIP code", "Optional"],
    ],
    stack: [LINKS.lightgbm, LINKS.mapie, LINKS.pymc, LINKS.okf],
    ship: [
      "A new model passes the selection rule against the linear baseline.",
      "The 0–4 year with-reading coverage gap is closed or explained.",
      "US validation (rule 7) is done before accuracy is quoted to dealers.",
    ],
  },
  {
    id: "L",
    icon: Hourglass,
    name: "Remaining life",
    ask: "How long will the battery last?",
    model:
      "L: state-space degradation model (Kalman filter with learned noise)",
    output:
      "Years and miles to 80% and 70%, with ranges; the route (retail, second life or recycle)",
    inputs: [
      [
        "Repeat health readings with dates",
        "VoltVault readings, Tekion service",
        "At least 2; leans on its prior until they span about 2 years",
      ],
      ["Odometer at each reading", "Tekion service", "Yes"],
      ["Health estimate today", "Model H", "Yes (the prior)"],
      [
        "Fast-charging share, miles a year, climate",
        "Connected-car API, ZIP code",
        "Optional",
      ],
    ],
    stack: [LINKS.okf, LINKS.lightgbm],
    why: "Today's ageing rate compares cars of different ages at one point in time, which mixes ageing with differences between model years. Remaining life must be learned from cars measured repeatedly over time. Only 9 vehicles have real capacity tests today.",
    ship: [
      "Beats the fleet-average slope, today's Bayesian line and a per-car straight line on held-out vehicles.",
      "Years-to-80% coverage is within 5 points of target.",
      "Validated on Tekion repeat readings.",
    ],
  },
  {
    id: "P",
    icon: BadgeDollarSign,
    name: "Fair trade-in price",
    ask: "What is the battery worth in the offer?",
    model: "P: hedonic trade-in value model",
    output:
      "Value of one health point, the battery adjustment and a 90% offer range",
    inputs: [
      [
        "Trade-in ACV, wholesale price, retail price, reconditioning, dates",
        "Tekion deal and inventory records",
        "Yes",
      ],
      [
        "Year, make, model, trim, mileage, region",
        "Tekion record, VIN decode",
        "Yes",
      ],
      [
        "Measured health at trade-in",
        "VoltVault reading (Model H's estimate and range without one)",
        "Yes",
      ],
      ["Pack kWh", "EPA", "Yes"],
    ],
    stack: [LINKS.statsmodels, LINKS.lightgbm],
    why: "No public dataset pairs used-EV prices with measured battery health. Model P learns from what dealers paid and received for traded EVs, so it needs 300 trade-ins with measured health first, and 50 per model for model-specific effects.",
    ship: [
      "The health coefficient is stable across time splits and its interval excludes zero.",
      "Error on held-out trade-in values beats the rule.",
      "90% offer-range coverage is within 5 points of target.",
    ],
  },
  {
    id: "agent",
    icon: Bot,
    name: "Appraisal agent",
    ask: "How do the answers become one offer?",
    model: "LangGraph on LangChain; calls H, L and P as tools",
    output: "A drafted offer and explanation that a person approves",
    inputs: [
      ["VIN decode, Tekion record, readings", "Gather step", "Yes"],
      [
        "Diagnostic screen photo",
        "Qwen3-VL via Ollama, or Tesseract.js",
        "Optional",
      ],
      ["Outputs of H, L and P", "Tool calls", "Yes"],
    ],
    stack: [LINKS.langgraph, LINKS.langchain, LINKS.ollama, LINKS.tesseract],
    why: "The agent does not compute numbers. Every number comes from a call to H, L or P; the LLM drafts text only. LangGraph gives a durable pause for approval, branches and a trace of every step.",
    ship: [
      "The graph pauses for approval and resumes after a restart.",
      "A test checks that each number in the explanation matches a tool output.",
    ],
  },
];

const RULES: { group: string; items: [string, string][] }[] = [
  {
    group: "Data",
    items: [
      [
        "Independent target",
        "Train on a measured capacity test or a real sale price, never on the car's own BMS number.",
      ],
      [
        "Split by car",
        "No car appears in more than one split; a car's repeat visits stay together.",
      ],
      [
        "Licences checked before use",
        "Non-commercial data is for research only and never trains a shipped model.",
      ],
      [
        "Training domain stored",
        "Outside a model's training range, the app falls back to the prior and says so.",
      ],
    ],
  },
  {
    group: "Evaluation",
    items: [
      [
        "Repeat cross-validation, grouped by car",
        "5 folds × 3 repeats, every metric with a 95% bootstrap interval.",
      ],
      [
        "A locked final test set, opened once per release",
        "The first 200+ US cars with diagnostic tests from Tekion service.",
      ],
      [
        "External validation before any claim to US dealers",
        "At least 200 US cars with diagnostic capacity tests.",
      ],
      [
        "Baselines in every report",
        "Fleet-average curve, age bins, linear regression and the model in use.",
      ],
      [
        "Selection rule",
        "A new model replaces the current one only if its error is at least 5% lower with an interval excluding zero, its range is no wider, and coverage is no lower overall or in any age group with 100+ test cars (smaller groups may not drop more than 5 points).",
      ],
      [
        "Coverage target by use",
        "Health and life displays use 80% ranges; pricing uses 90% ranges.",
      ],
    ],
  },
  {
    group: "Honesty",
    items: [
      [
        "Held-out numbers only",
        "Until the US locked test exists, results are labelled “549 held-out cars from Czechia, Slovakia and Poland”.",
      ],
      [
        "Failures are reported",
        "A model that loses the selection rule is still listed, as gradient boosting is today.",
      ],
      [
        "Tests stay green",
        `All ${F.BACKEND_TESTS} backend tests and ${F.BROWSER_TESTS} browser tests pass.`,
      ],
    ],
  },
];

type Step = "done" | "planned" | "waits";
const BUILD: [number, string, string, Step, string][] = [
  [
    1,
    "Models",
    "Evaluation harness: grouped CV, bootstrap intervals, baseline table",
    "done",
    "Turn 4",
  ],
  [
    2,
    "Models",
    "Data check: does the original Zenodo record have make and model?",
    "done",
    "Turn 4: it does not",
  ],
  [
    3,
    "Models",
    "Tighten the trend rule and the price threshold (300 pooled, 50 per model)",
    "done",
    "Turn 4",
  ],
  [
    4,
    "Models",
    "Model L: field datasets downloaded, labels and licences recorded",
    "done",
    "Turn 7: RWTH fleet capacity tests; the other datasets have no labels or are not cleared",
  ],
  [
    5,
    "Models",
    "Model L: state-space model with learned noise",
    "done",
    "Turn 7: tested, not used; it lost the selection rule on held-out cars",
  ],
  [
    6,
    "Agent",
    "Appraisal agent (LangGraph + LangChain) on today's models",
    "done",
    "Turn 5",
  ],
  [
    7,
    "Platform",
    "APC partner application and data-sharing agreement",
    "waits",
    "Tekion approval",
  ],
  [
    8,
    "Platform",
    "Pilot platform: receiver, raw events, worker, clean tables, outbox",
    "done",
    "Turn 6; CSV imports run on it",
  ],
  [
    9,
    "Platform",
    "APC mapping, backfill, nightly reconcile, dealer status view",
    "planned",
    "Built on our own APC sandbox in Turn 6; Tekion's sandbox after task 7",
  ],
  [
    10,
    "Platform",
    "Shadow mode at 1 dealer for 4 weeks",
    "waits",
    "Shadow mode is built (Turn 6); needs a pilot dealer",
  ],
  [
    11,
    "Platform",
    "Repair-order battery extraction (LangChain)",
    "planned",
    "Built in Turn 6. Scores are on synthetic notes, upper bound, not real-world performance; real labelled repair orders still needed",
  ],
  [
    12,
    "Models",
    "Locked US test of Model H; new models if the data allows",
    "waits",
    "Turn 9: six other models ran and lost the selection rule; the locked US test is built and waits for 200 Tekion tests",
  ],
  [
    13,
    "Models",
    "Model P on trade-ins joined to readings",
    "waits",
    "Turn 8: the pipeline runs end to end; it trains after 300 measured trade-ins",
  ],
  [
    14,
    "Platform",
    "Write-back on, pilot to 5–20 dealers; pen test",
    "planned",
    "Turn 10: scans, fixes and the pen-test scope are done; the pilot needs task 10 and the pen test an outside tester",
  ],
];
const STEP_LABEL: Record<Step, string> = {
  done: "Done",
  planned: "Planned",
  waits: "Waits on Tekion",
};

const PLATFORM: { title: string; items: string[] }[] = [
  {
    title: "Tekion (APC)",
    items: [
      "Webhooks: deals, service ROs, inventory",
      "APIs: backfill + nightly reconcile",
      "Appraisal write-back",
    ],
  },
  {
    title: "Ingest",
    items: [
      "Webhook receiver: verify, store, ack",
      "Worker: EV filter, mapping, dedupe",
    ],
  },
  {
    title: "Store",
    items: [
      "Raw events",
      "Clean tables with data contracts",
      "Postgres (pilot), lakehouse (scale)",
    ],
  },
  { title: "Nightly jobs", items: ["Train + test H, L, P", "Drift check"] },
  {
    title: "Serve",
    items: ["Model service", "LangGraph agent", "VoltVault app", "Outbox"],
  },
];
// Turn 10, measured on the development machine (docs/scale.md, docs/security/README.md).
const SCALE: [string, string][] = [
  [
    "Queue",
    "Postgres by default; Kafka or Redpanda by one setting. A real Redpanda round trip is tested.",
  ],
  [
    "Clean tables",
    "dbt rebuilds them from raw events: identical to the Python worker on all 5 tables, 32 dbt tests passing.",
  ],
  [
    "Raw events",
    "Copied to an Apache Iceberg table on S3-compatible storage; a rerun never duplicates.",
  ],
  ["Jobs", "Cron and Airflow run one shared list of 14 jobs."],
  [
    "Model versions",
    "MLflow holds every one; the JSON registry the app serves stays in step.",
  ],
  [
    "Model service",
    "ONNX Runtime: within 0.01 points of the in-process model on 546 of 549 held-out cars; 3 differ, by up to 0.37 points.",
  ],
  [
    "Speed",
    "Appraisal response on PostgreSQL: p95 88 ms over 400 requests, 8 at a time, against a 2 s target.",
  ],
  [
    "Security",
    "Dependency scans clean after upgrades, no high finding in static analysis, every staff read of VIN-level data logged. The external pen test is not done yet.",
  ],
];
const LOOP = [
  "An approved appraisal goes to Tekion.",
  "When the traded car is sold or wholesaled, that value comes back.",
  "That value becomes a training label for Model P.",
  "Each service visit with a battery test does the same for Models H and L.",
];

/** Plain words for a model's registry status. */
const statusLabel = (m: RegistryModel) =>
  m.status === "in_use"
    ? "In use"
    : m.status === "research"
      ? "Research"
      : m.held_out || m.tested
        ? "Tested, not used"
        : "Waiting for data";
/** The label already says whether a model is in use. */
const plainName = (name: string) => name.replace(/ challenger$/, "");

const ci = (x: number[] | null, digits = 2) =>
  x ? ` (95% CI ${x[0].toFixed(digits)}–${x[1].toFixed(digits)})` : "";
const pct = (x: number) => `${Math.round(x * 100)}%`;
const wilson = (x: number[]) =>
  ` (95% Wilson interval ${(x[0] * 100).toFixed(1)}–${(x[1] * 100).toFixed(1)}%)`;
/** Coverage as a count when the sample is small enough that a count is clearer. */
function Coverage({ m, rows }: { m: Metric; rows?: number }) {
  const n = m.rows ?? rows;
  if (m.inside != null && n && m.coverage_wilson)
    return (
      <>
        <strong>
          {m.inside} of {n}
        </strong>
        <small>{wilson(m.coverage_wilson)}</small>
      </>
    );
  return (
    <>
      {pct(m.coverage)}
      <small>{ci(m.coverage_ci?.map((x) => x * 100) ?? null, 0)}</small>
    </>
  );
}

function Chip({ r }: { r: Ref }) {
  return (
    <a className="tp-chip stack" href={r.url} target="_blank" rel="noreferrer">
      {r.label} <ExternalLink size={11} aria-hidden="true" className="tp-ext" />
    </a>
  );
}

function Held({ m }: { m: RegistryModel }) {
  if (!m.held_out)
    return (
      <p className="tp-none" data-testid={`held-out-${m.id}`}>
        {m.note && m.note !== "Not yet evaluated"
          ? m.note.replace(/\.?$/, ".")
          : "Not yet evaluated."}
      </p>
    );
  const h = m.held_out;
  return (
    <ul className="tp-held" data-testid={`held-out-${m.id}`}>
      <li>
        <strong>{h.mean_abs_error.toFixed(2)} points</strong>
        <span>average error</span>
        <small>{ci(h.mean_abs_error_ci)}</small>
      </li>
      <li>
        {h.inside != null && h.coverage_wilson ? (
          <>
            <strong>
              {h.inside} of {h.rows}
            </strong>{" "}
            <span>hidden tests inside the 80% range</span>
            <small>{wilson(h.coverage_wilson)}</small>
          </>
        ) : (
          <>
            <strong>{pct(h.coverage)}</strong>
            <span>inside the 80% range</span>
            <small>{ci(h.coverage_ci?.map((x) => x * 100) ?? null, 0)}</small>
          </>
        )}
      </li>
      <li>
        <strong>{h.mean_width.toFixed(1)} points</strong>
        <span>range width</span>
      </li>
      <li className="tp-held-label">
        {h.sample && (
          <b className="tp-held-sample" data-testid={`sample-${m.id}`}>
            {h.sample}
          </b>
        )}
        On {h.label}: {h.kind}.
      </li>
    </ul>
  );
}

function ModelPanel({ p, reg }: { p: Pillar; reg?: Registry }) {
  const ids =
    p.id === "H"
      ? [
          "H",
          "reading_correction",
          "H-gbm",
          "H-lgbm",
          "H-lgbm-reading",
          "H-hybrid",
          "H-bayes",
          "H-bayes-reading",
          "reading-by-band",
          "reading-by-age",
        ]
      : p.id === "L"
        ? ["L", "L-v2", "L-kalman", "L-knee"]
        : p.id === "P"
          ? ["P", "P-hedonic", "P-car-value"]
          : [p.id];
  const models = reg?.models.filter((m) => ids.includes(m.id)) ?? [];
  const used = models.filter((m) => m.status === "in_use");
  const others = models.filter((m) => m.status !== "in_use");
  return (
    <>
      <div className="tp-intro">
        <h2>{p.ask}</h2>
        <p>
          <strong>Output:</strong> {p.output}
        </p>
      </div>

      <TechVisual id={p.id} reg={reg} />

      <section className="tp-block">
        <h3>In the app today</h3>
        {!reg && <p className="tp-none">Loading the model registry…</p>}
        <div className="tp-cards">
          {used.map((m) => (
            <div key={m.id} className="tp-card">
              <ModelHead m={m} />
              <Held m={m} />
              <ModelNotes m={m} />
            </div>
          ))}
        </div>
      </section>

      <section className="tp-block tp-two">
        <div>
          <h3>What goes in</h3>
          <div className="tp-scroll">
            <table className="tp-table">
              <thead>
                <tr>
                  <th scope="col">Input</th>
                  <th scope="col">Source</th>
                  <th scope="col">Required</th>
                </tr>
              </thead>
              <tbody>
                {p.inputs.map(([a, b, c]) => (
                  <tr key={a}>
                    <th scope="row">{a}</th>
                    <td>{b}</td>
                    <td>{c}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div>
          <h3>The plan</h3>
          <div className="tp-card">
            <p>
              <strong>{p.model}</strong>
            </p>
            {p.why && <p>{p.why}</p>}
            <p className="tp-chips" aria-label="Planned stack">
              {p.stack.map((s) => (
                <Chip key={s.label} r={s} />
              ))}
            </p>
            <h4>Ships when</h4>
            <ul className="tp-list tp-checks">
              {p.ship.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {p.id === "H" && <HealthResults reg={reg} />}
      {p.id === "H" && (
        <Suspense fallback={null}>
          <RealCarsCurve />
        </Suspense>
      )}
      {p.id === "L" && <LifeResults reg={reg} />}

      {others.length > 0 && (
        <section className="tp-block">
          <h3>Other models, not in use</h3>
          <p className="muted tp-hint">
            We only switch models when the new one has clearly lower error and a
            range that is just as reliable. Open one to see the details.
          </p>
          <div className="tp-others">
            {others.map((m) => (
              <details key={m.id} className="tp-other">
                <summary>
                  <ChevronRight size={18} aria-hidden="true" />
                  <span className="tp-other-name">
                    <strong>{plainName(m.name)}</strong>
                    <small>
                      {m.held_out
                        ? `${m.held_out.mean_abs_error.toFixed(2)} points average error`
                        : (m.tested ?? "Not yet evaluated")}
                    </small>
                  </span>
                  <span
                    className={`tp-status ${m.status === "retired" ? "challenger" : m.status}`}
                  >
                    {statusLabel(m)}
                  </span>
                </summary>
                <p>
                  <code>{m.version}</code> {m.method}
                </p>
                <Held m={m} />
                <ModelNotes m={m} />
              </details>
            ))}
          </div>
        </section>
      )}
    </>
  );
}

function ModelHead({ m }: { m: RegistryModel }) {
  return (
    <>
      <p className="tp-card-head">
        <strong>{plainName(m.name)}</strong>
        <span
          className={`tp-status ${m.status === "retired" ? "challenger" : m.status}`}
        >
          {statusLabel(m)}
        </span>
      </p>
      <p>
        {m.method} <code>{m.version}</code>
      </p>
    </>
  );
}

function ModelNotes({ m }: { m: RegistryModel }) {
  return (
    <>
      <p className="muted small">
        Trained on:{" "}
        {m.training.datasets.length
          ? m.training.datasets
              .map((d) => DATASET_NAMES[d]?.label ?? d)
              .join(", ")
          : "no training data"}
        {m.training.note ? `. ${m.training.note}` : ""}
      </p>
      {m.held_out && m.note && <p className="muted small">{m.note}.</p>}
      {m.planned && <p className="muted small">Next: {m.planned}.</p>}
    </>
  );
}

/** Average error as a number with a bar, so the rows compare at a glance. */
function ErrorCell({ m, max }: { m: Metric; max: number }) {
  return (
    <td>
      {m.mean_abs_error.toFixed(2)}
      <small>{ci(m.mean_abs_error_ci)}</small>
      <span
        className="tp-bar"
        aria-hidden="true"
        style={{ width: `${(m.mean_abs_error / max) * 100}%` }}
      />
    </td>
  );
}

function LifeResults({ reg }: { reg?: Registry }) {
  const v2 = reg?.models.find((m) => m.id === "L-v2");
  const k = reg?.models.find((m) => m.id === "L-kalman");
  const h = k?.held_out;
  if (!k || !h) return null;
  const rows: [string, Metric, boolean][] = [
    [plainName(k.name), h, k.status === "in_use"],
    ...k.baselines.map(
      (b) => [b.label, b, b.in_use] as [string, Metric, boolean],
    ),
  ];
  const max = Math.max(...rows.map(([, m]) => m.mean_abs_error));
  const inUse = k.baselines.find((b) => b.in_use);
  return (
    <section className="tp-block" aria-labelledby="tp-life-results">
      <h3 id="tp-life-results">Where remaining life stands</h3>
      {h.sample && (
        <p className="tp-held-sample" data-testid="life-sample">
          {h.sample}
        </p>
      )}
      <p data-testid="life-results-label">
        Results on {h.label}: {h.kind}. 80% range target. {k.training.note}.
      </p>
      <p>
        {v2?.status === "in_use"
          ? "Version 2 passed the selection rule and is in use."
          : "Version 2 has the lowest error here, but its range is wider and 9 cars cannot rule out luck, so it did not pass the selection rule. The Bayesian line stays in use."}
        {inUse && inUse.coverage < 0.8 && inUse.inside != null
          ? ` The line's 80% range held ${inUse.inside} of ${h.rows} hidden tests; with 9 cars that cannot justify a model change.`
          : ""}{" "}
        No car's tests fall below 80%, so the years-to-80% range cannot be
        checked yet.
      </p>
      <div className="tp-scroll">
        <table className="tp-table">
          <thead>
            <tr>
              <th scope="col">Method</th>
              <th scope="col">Average error (points)</th>
              <th scope="col">Coverage of the 80% range</th>
              <th scope="col">Range width (points)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, m, used]) => (
              <tr key={label} className={used ? "tp-in-use" : undefined}>
                <th scope="row">
                  {label}
                  {used && !label.includes("(in use)") ? " (in use)" : ""}
                </th>
                <ErrorCell m={m} max={max} />
                <td>
                  <Coverage m={m} rows={h.rows} />
                </td>
                <td>{m.mean_width.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {k.watch && (
        <p className="tp-watch" data-testid="life-watch">
          <strong>Watch item:</strong> {k.watch}.
        </p>
      )}
    </section>
  );
}

function HealthResults({ reg }: { reg?: Registry }) {
  const h = reg?.models.find((m) => m.id === "H");
  const r = reg?.models.find((m) => m.id === "reading_correction");
  const g = reg?.models.find((m) => m.id === "H-gbm");
  const turn9 = (ids: string[]) =>
    ids.flatMap((id) => {
      const m = reg?.models.find((x) => x.id === id);
      return m?.held_out
        ? [
            [
              `${m.name.replace("Battery health: ", "").replace(/^./, (c) => c.toUpperCase())} (${m.status === "in_use" ? "passed the rule" : "tested, not used"})`,
              m.held_out,
              false,
            ] as [string, Metric, boolean],
          ]
        : [];
    });
  if (!h?.held_out || !r?.held_out) return null;
  const rows: [string, Metric, boolean][] = [
    ...h.baselines.map(
      (b) => [b.label, b, b.in_use] as [string, Metric, boolean],
    ),
    ...(g?.held_out
      ? [
          ["Gradient boosting, no reading", g.held_out, false] as [
            string,
            Metric,
            boolean,
          ],
        ]
      : []),
    ...turn9(["H-lgbm", "H-bayes"]),
    ["Linear + learned reading correction", r.held_out, true],
    ...turn9([
      "H-hybrid",
      "H-lgbm-reading",
      "H-bayes-reading",
      "reading-by-band",
      "reading-by-age",
    ]),
  ];
  const max = Math.max(...rows.map(([, m]) => m.mean_abs_error));
  return (
    <section className="tp-block" aria-labelledby="tp-results">
      <h3 id="tp-results">Where the health model stands</h3>
      <p>
        Results on {h.held_out.label}, 80% range target. These cars were already
        used to choose linear over gradient boosting, so they count as
        development data; the clean test is the US set.
      </p>
      <div className="tp-scroll">
        <table className="tp-table">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Average error (points)</th>
              <th scope="col">Coverage of the 80% range</th>
              <th scope="col">Range width (points)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, m, inUse]) => (
              <tr key={label} className={inUse ? "tp-in-use" : undefined}>
                <th scope="row">
                  {label}
                  {inUse ? " (in use)" : ""}
                </th>
                <ErrorCell m={m} max={max} />
                <td>
                  {pct(m.coverage)}
                  <small>
                    {ci(m.coverage_ci?.map((x) => x * 100) ?? null, 0)}
                  </small>
                </td>
                <td>{m.mean_width.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="tp-two">
        <div className="tp-scroll">
          <table className="tp-table">
            <caption>Coverage by age group, 80% target</caption>
            <thead>
              <tr>
                <th scope="col">Age group</th>
                <th scope="col">Test cars</th>
                <th scope="col">No reading</th>
                <th scope="col">With reading</th>
              </tr>
            </thead>
            <tbody>
              {h.held_out.by_age_group.map((a, i) => {
                const w = r.held_out!.by_age_group[i];
                const next = h.held_out!.by_age_group[i + 1];
                return (
                  <tr key={a.from_years}>
                    <th scope="row">
                      {next
                        ? `${a.from_years}–${next.from_years}`
                        : `${a.from_years}+`}{" "}
                      yrs
                    </th>
                    <td>{a.cars}</td>
                    <td className={a.coverage < 0.75 ? "tp-low" : undefined}>
                      {pct(a.coverage)}
                      <small>
                        {ci(a.coverage_ci?.map((x) => x * 100) ?? null, 0)}
                      </small>
                    </td>
                    <td className={w.coverage < 0.75 ? "tp-low" : undefined}>
                      {pct(w.coverage)}
                      <small>
                        {ci(w.coverage_ci?.map((x) => x * 100) ?? null, 0)}
                      </small>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div>
          <h4>What this tells us</h4>
          <ul className="tp-list">
            <li>
              Age and mileage explain most of it. Without a reading, more
              complex models barely help. With one, LightGBM has lower error,
              but in cross-validation its range holds slightly less often, so it
              is not used. Make, model and chemistry are the next inputs to get.
            </li>
            <li>
              The ranges miss their target with a reading for cars under 4
              years, and without one for 5–7 year olds.
            </li>
            <li>Small groups are noise: 24 cars prove nothing yet.</li>
            {reg?.us_validation && (
              <li data-testid="tp-us-validation">
                <strong>{reg.us_validation.label}.</strong>{" "}
                {reg.us_validation.locked
                  ? "The locked US set is full."
                  : "Until 200 US tests arrive, these results are the European development test and are labelled that way."}
              </li>
            )}
            <li>
              Not validated on US cars. The label is an Aviloo test, not a
              teardown, so its error is a floor on provable accuracy.
            </li>
            <li>
              The original data has no make, model or chemistry column (checked
              14 Dec 2026).
            </li>
          </ul>
        </div>
      </div>
    </section>
  );
}

/** Presentation page: docs/TECH_PLAN.md, with live model status from the registry. */
export function TechPlan({
  nav,
  footer,
}: {
  nav?: ReactNode;
  footer?: ReactNode;
}) {
  // Visitors get the site's top bar; signed-in staff see it inside the app shell.
  const Body = nav ? "main" : "div";
  // Braces matter: newer browsers return a Promise from scrollTo.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);
  const [active, setActive] = useState(0);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const reg = useQuery({
    queryKey: ["model-registry"],
    queryFn: async (): Promise<Registry> => {
      const r = await fetch("/api/public/model-registry");
      if (!r.ok) throw new Error("registry unavailable");
      return r.json();
    },
    retry: false,
    staleTime: 300_000,
  });
  const p = PILLARS[active];
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (active + step + PILLARS.length) % PILLARS.length;
    setActive(next);
    tabs.current[next]?.focus();
  };

  const intro = (
    <>
      A health model trained on 2,742 real EVs, a life forecast and a pricing
      rule answer the three questions in the problem statement: battery health,
      remaining life and fair trade-in price. An appraisal agent ties them into
      one offer that a person approves. A model ships only if it beats the
      simpler one already in use.
    </>
  );
  const registryError = reg.isError && (
    <p className="tp-none">
      The model registry could not be loaded, so live model status is not shown.
    </p>
  );
  const pillarTabs = (
    <div
      className="tp-tabs"
      role="tablist"
      aria-label="Models"
      onKeyDown={onKey}
    >
      {PILLARS.map((x, i) => (
        <button
          key={x.id}
          ref={(el) => {
            tabs.current[i] = el;
          }}
          role="tab"
          id={`tp-tab-${x.id}`}
          aria-selected={i === active}
          aria-controls={`tp-panel-${x.id}`}
          tabIndex={i === active ? 0 : -1}
          className="tp-tab"
          onClick={() => setActive(i)}
        >
          <x.icon size={22} aria-hidden="true" />
          <span>
            <strong>{x.name}</strong>
            <small>{x.id === "agent" ? "Agent" : `Model ${x.id}`}</small>
          </span>
        </button>
      ))}
    </div>
  );

  return (
    <div className={nav ? "tp on-site" : "page tp in-app"}>
      {nav}
      <Body>
        {nav ? (
          <section className="lp-hero tp-site-hero">
            <div className="lp-hero-split">
              <div className="lp-hero-content">
                <h1 className="lp-h1">
                  The technology{" "}
                  <span className="lp-h1-proof">behind VoltVault</span>
                </h1>
                <p className="lp-hero-sub">{intro}</p>
                {registryError}
                <ul className="lp-hero-proof" aria-label="Proof points">
                  <li>
                    <ShieldCheck size={16} aria-hidden="true" />
                    <span>
                      Trained on{" "}
                      <strong>{F.MODEL_CARS.toLocaleString("en-US")}</strong>{" "}
                      real EVs
                    </span>
                  </li>
                  <li>
                    <Car size={16} aria-hidden="true" />
                    <span>
                      <strong>{F.HELD_OUT_CARS}</strong> cars kept for testing
                    </span>
                  </li>
                  <li>
                    <UserCheck size={16} aria-hidden="true" />
                    <span>
                      A <strong>person</strong> approves every offer
                    </span>
                  </li>
                </ul>
              </div>
              <HeroPack />
            </div>
            {pillarTabs}
          </section>
        ) : (
          <>
            <PageBanner
              label="Technology"
              title="The technology behind VoltVault"
            >
              {intro}
            </PageBanner>
            {registryError}
            {pillarTabs}
          </>
        )}

        <section
          className="tp-panel"
          role="tabpanel"
          id={`tp-panel-${p.id}`}
          aria-labelledby={`tp-tab-${p.id}`}
        >
          <ModelPanel p={p} reg={reg.data} />
        </section>

        <nav className="tp-jump" aria-label="More on this page">
          <a href="#tp-platform">Tekion data platform</a>
          <a href="#tp-rules">Robustness rules</a>
          <a href="#tp-build">Build order</a>
          <a href="#tp-not">Not in the plan</a>
        </nav>

        <section className="tp-section" aria-labelledby="tp-platform">
          <h2 id="tp-platform">Tekion data platform</h2>
          <p>
            Tekion data trains all three models, and approved appraisals flow
            back into Tekion. Access goes through Tekion's Automotive Partner
            Cloud after approval and a signed data agreement; endpoint details
            are partner-gated and not assumed here.
          </p>
          <ol className="tp-platform" aria-label="Data flow, left to right">
            {PLATFORM.map((b, i) => (
              <li key={b.title}>
                <div className="tp-flow-box">
                  <span className="tp-flow-title">{b.title}</span>
                  <ul>
                    {b.items.map((x) => (
                      <li key={x}>{x}</li>
                    ))}
                  </ul>
                </div>
                {i < PLATFORM.length - 1 && (
                  <ArrowRight
                    size={18}
                    aria-hidden="true"
                    className="tp-flow-arrow"
                  />
                )}
              </li>
            ))}
          </ol>
          <h3>The loop that makes it learn</h3>
          <ol className="tp-loop-steps">
            {LOOP.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ol>
          <p className="muted small">
            The limit is labels, not volume: most Tekion events carry no battery
            measurement, so the platform's first job is to make each battery
            test easy to capture and connect.
          </p>
          <h3>Scale profile and production checks</h3>
          <p className="muted small">
            The pilot stays one database, one API and one worker. Each scale
            tool is a configuration change, runnable locally:
          </p>
          <ul className="tp-scale" data-testid="tp-scale">
            {SCALE.map(([t, d]) => (
              <li key={t}>
                <strong>{t}</strong> {d}
              </li>
            ))}
          </ul>
        </section>

        <section className="tp-section" aria-labelledby="tp-rules">
          <h2 id="tp-rules">Robustness rules (apply to H, L and P)</h2>
          <div className="tp-rule-groups">
            {RULES.map((g, gi) => (
              <div key={g.group} className="tp-card">
                <h3>{g.group}</h3>
                <ol
                  start={
                    1 +
                    RULES.slice(0, gi).reduce((n, x) => n + x.items.length, 0)
                  }
                >
                  {g.items.map(([t, d]) => (
                    <li key={t}>
                      <strong>{t}.</strong> {d}
                    </li>
                  ))}
                </ol>
              </div>
            ))}
          </div>
        </section>

        <section className="tp-section" aria-labelledby="tp-build">
          <h2 id="tp-build">Build order</h2>
          <div className="tp-rule-groups tp-build">
            {(["done", "planned", "waits"] as Step[]).map((step) => {
              const tasks = BUILD.filter((b) => b[3] === step);
              return (
                <div key={step} className="tp-card">
                  <h3>
                    <span className={`tp-step ${step}`}>
                      {STEP_LABEL[step]}
                    </span>{" "}
                    {tasks.length} of {BUILD.length}
                  </h3>
                  <ul>
                    {tasks.map(([n, track, task, , when]) => (
                      <li key={n}>
                        <strong>
                          {n}. {task}
                        </strong>
                        <small>
                          {track}. {when}
                        </small>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </section>

        <section className="tp-section" aria-labelledby="tp-not">
          <h2 id="tp-not">Not in the plan</h2>
          <p>
            Health from charging-voltage curves (physics-informed models such as{" "}
            <Chip r={LINKS.pinn} />
            ). It needs detailed voltage and current curves, which connected-car
            APIs generally do not expose. Revisit only if a data source with raw
            curves is confirmed.
          </p>
          {reg.data && (
            <p className="muted small">
              Model registry as of {reg.data.as_of}.
            </p>
          )}
        </section>
      </Body>
      {footer}
    </div>
  );
}
