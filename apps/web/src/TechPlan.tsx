import { useRef, useState, type ReactNode, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
  ArrowRight,
  BadgeDollarSign,
  BatteryCharging,
  Database,
  ExternalLink,
  Hourglass,
  Layers,
} from "lucide-react";
import { GEOTAB_EVS, MODEL_CARS } from "./facts";

type Ref = { label: string; url: string };
type Status = "shipped" | "roadmap";
type Row = {
  what: string;
  tech: string;
  status: Status;
  stack: Ref[];
  data: Ref[];
};
type Pillar = {
  id: string;
  icon: typeof BatteryCharging;
  name: string;
  output: string;
  flow: { data: string[]; model: string[]; output: string[] };
  rows: Row[];
};

const L = {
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
  pinn: { label: "PINN4SOH", url: "https://github.com/wang-fujin/PINN4SOH" },
  pybamm: { label: "PyBaMM", url: "https://github.com/pybamm-team/PyBaMM" },
  smartcar: { label: "Smartcar", url: "https://smartcar.com/docs" },
  enode: { label: "Enode", url: "https://developers.enode.com" },
  pbt: { label: "PBT", url: "https://github.com/Ruifeng-Tan/PBT" },
  batterylife: {
    label: "BatteryLife",
    url: "https://github.com/Ruifeng-Tan/BatteryLife",
  },
  batteryml: {
    label: "Microsoft BatteryML",
    url: "https://github.com/microsoft/BatteryML",
  },
  statsmodels: {
    label: "statsmodels",
    url: "https://github.com/statsmodels/statsmodels",
  },
  langgraph: {
    label: "LangGraph",
    url: "https://github.com/langchain-ai/langgraph",
  },
  ollama: {
    label: "Ollama + Qwen3-VL",
    url: "https://github.com/ollama/ollama",
  },
  tesseract: {
    label: "Tesseract.js",
    url: "https://github.com/naptha/tesseract.js",
  },
  onnx: {
    label: "ONNX Runtime",
    url: "https://github.com/microsoft/onnxruntime",
  },
  fastapi: { label: "FastAPI", url: "https://github.com/fastapi/fastapi" },
  transformers: {
    label: "Transformers.js (MiniLM, Whisper tiny)",
    url: "https://github.com/huggingface/transformers.js",
  },
  zxing: { label: "ZXing", url: "https://github.com/zxing-js/library" },
  py: { label: "Pure Python, in this repo", url: "" },
};
const D = {
  zenodo: {
    label: `Used-EV SoH tests, ${MODEL_CARS.toLocaleString("en-US")} cars`,
    url: "https://doi.org/10.5281/zenodo.22643868",
  },
  matr: { label: "MIT/Stanford/Toyota cells", url: "https://data.matr.io/1/" },
  calce: { label: "CALCE", url: "https://calce.umd.edu/battery-data" },
  oxford: {
    label: "Oxford degradation",
    url: "https://ora.ox.ac.uk/objects/uuid:03ba4b01-cfed-46d3-9b1a-7d4a7bdf6fac",
  },
  nasa: {
    label: "NASA PCoE",
    url: "https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/",
  },
  batterylife: {
    label: "BatteryLife, 990 batteries",
    url: "https://github.com/Ruifeng-Tan/BatteryLife",
  },
  geotab: {
    label: `Geotab, ${GEOTAB_EVS} EVs`,
    url: "https://www.geotab.com/press-release/ev-battery-health-degradation-fast-charging-study/",
  },
  epa: {
    label: "EPA vehicle data",
    url: "https://www.fueleconomy.gov/feg/ws/",
  },
  bnef: {
    label: "BNEF pack prices",
    url: "https://about.bnef.com/insights/clean-transport/lithium-ion-battery-pack-prices-fall-to-108-per-kilowatt-hour",
  },
  vpic: { label: "NHTSA vPIC", url: "https://vpic.nhtsa.dot.gov/api/" },
  tekionService: { label: "Tekion service readings", url: "" },
  tekionDeals: { label: "Tekion closed deals (CSV export)", url: "" },
  dealerReadings: { label: "Dealer's confirmed readings", url: "" },
  telemetry: { label: "Charging telemetry", url: "" },
};

const PILLARS: Pillar[] = [
  {
    id: "health",
    icon: BatteryCharging,
    name: "Battery health",
    output: "Health %, with an 80% range",
    flow: {
      data: ["Age, mileage, pack size", "BMS reading", "Confirmed readings"],
      model: [
        "Linear model + Mondrian conformal",
        "Learned BMS correction",
        "Closed-form Bayesian update",
      ],
      output: ["Health today", "80% range", "Per-number accuracy"],
    },
    rows: [
      {
        what: "Health without a reading",
        tech: "Linear model on age, mileage and pack size, with Mondrian conformal 80% ranges per age group",
        status: "shipped",
        stack: [L.py],
        data: [D.zenodo],
      },
      {
        what: "Correcting the car's BMS",
        tech: "Learned bias and noise of the dashboard reading, fitted with the Optimized Kalman Filter objective",
        status: "shipped",
        stack: [L.py],
        data: [D.zenodo],
      },
      {
        what: "Health from this pack's history",
        tech: "Closed-form Bayesian line fit: the health model is the prior, each confirmed reading updates it; Geotab fleet average as fallback",
        status: "shipped",
        stack: [L.py],
        data: [D.zenodo, D.geotab, D.dealerReadings],
      },
      {
        what: "Health without a reading, nonlinear",
        tech: "Quantile gradient boosting with conformal ranges. Benchmarked; ships only if it clearly beats the linear model",
        status: "roadmap",
        stack: [L.lightgbm, L.mapie],
        data: [D.zenodo],
      },
      {
        what: "Per-model health",
        tech: "Hierarchical Bayesian model: model, make, fleet",
        status: "roadmap",
        stack: [L.pymc],
        data: [D.zenodo, D.tekionService],
      },
      {
        what: "Health from everyday charging",
        tech: "Incremental capacity analysis + physics-informed neural net",
        status: "roadmap",
        stack: [L.pinn, L.pybamm],
        data: [D.matr, D.calce, D.oxford],
      },
      {
        what: "Live vehicle data",
        tech: "Connected-car telemetry",
        status: "roadmap",
        stack: [L.smartcar, L.enode],
        data: [D.telemetry],
      },
    ],
  },
  {
    id: "life",
    icon: Hourglass,
    name: "Remaining life",
    output: "Years and miles to 80% and 70%",
    flow: {
      data: ["Repeat readings", "Health model prior", "Pack size"],
      model: [
        "Bayesian forecast",
        "Route probabilities",
        "Value-of-information planner",
      ],
      output: ["Years to 80% / 70%", "Miles left", "Retail or second life"],
    },
    rows: [
      {
        what: "Years and miles to 80% and 70%",
        tech: "Threshold crossings of the Bayesian forecast, with an 80% range; miles from observed annual driving",
        status: "shipped",
        stack: [L.py],
        data: [D.zenodo, D.dealerReadings],
      },
      {
        what: "Retail, disclosure or second life",
        tech: "Route probabilities over the next 3 years from the forecast posterior",
        status: "shipped",
        stack: [L.py],
        data: [D.dealerReadings],
      },
      {
        what: "Which battery to test next",
        tech: "Value-of-information planner: how much one more reading firms up the route",
        status: "shipped",
        stack: [L.py],
        data: [D.dealerReadings],
      },
      {
        what: "Health and ageing rate, tracked over time",
        tech: "Kalman filter with learned noise",
        status: "roadmap",
        stack: [L.okf],
        data: [D.tekionService],
      },
      {
        what: "Curve shape with the knee",
        tech: "Battery foundation model, fine-tuned",
        status: "roadmap",
        stack: [L.pbt, L.batterylife],
        data: [D.batterylife, D.matr],
      },
      {
        what: "Remaining useful life benchmarks",
        tech: "Remaining-life models and baselines",
        status: "roadmap",
        stack: [L.batteryml],
        data: [D.nasa, D.calce],
      },
      {
        what: "Ageing from how it's driven",
        tech: "Gradient boosting on fast-charging share, climate, miles a year",
        status: "roadmap",
        stack: [L.lightgbm],
        data: [D.telemetry, D.geotab],
      },
    ],
  },
  {
    id: "price",
    icon: BadgeDollarSign,
    name: "Fair trade-in price",
    output: "Battery-adjusted offer",
    flow: {
      data: ["Dealer EV sales", "Pack size", "Pack cost"],
      model: [
        "Pack value",
        "OLS sales calibration",
        "This pack vs a typical one",
      ],
      output: ["Value per health point", "Offer range", "Buyer report"],
    },
    rows: [
      {
        what: "Battery adjustment",
        tech: "(Forecast health in 3 years minus a typical car of the same age and mileage) x value of one point, capped by policy",
        status: "shipped",
        stack: [L.py],
        data: [D.zenodo],
      },
      {
        what: "Pack value",
        tech: "Pack kWh x $/kWh",
        status: "shipped",
        stack: [],
        data: [D.epa, D.bnef],
      },
      {
        what: "Value of one health point, from sales",
        tech: "OLS on the dealer's own EV sales; used only when its 80% range excludes zero",
        status: "shipped",
        stack: [L.py],
        data: [D.tekionDeals],
      },
      {
        what: "Vehicle identity and recalls",
        tech: "VIN decode",
        status: "shipped",
        stack: [],
        data: [D.vpic],
      },
      {
        what: "Value of one health point, across the market",
        tech: "Hedonic regression: price on age, mileage, model, health",
        status: "roadmap",
        stack: [L.lightgbm, L.statsmodels],
        data: [D.tekionDeals],
      },
      {
        what: "Risk-adjusted offer",
        tech: "Expected value minus a conformal uncertainty discount",
        status: "roadmap",
        stack: [L.mapie],
        data: [D.zenodo],
      },
    ],
  },
];

const SHARED: { what: string; status: Status; stack: Ref[] }[] = [
  {
    what: "Reads diagnostic screens and VIN barcodes",
    status: "shipped",
    stack: [L.tesseract, L.zxing, L.ollama],
  },
  {
    what: "Help search and voice, in the browser",
    status: "shipped",
    stack: [L.transformers],
  },
  { what: "Serves the models", status: "shipped", stack: [L.fastapi] },
  {
    what: "Appraisal agent, person approves",
    status: "roadmap",
    stack: [L.langgraph],
  },
  { what: "Model serving at scale", status: "roadmap", stack: [L.onnx] },
];

const STATUS_LABEL: Record<Status, string> = {
  shipped: "Shipped",
  roadmap: "Roadmap",
};

function StatusChip({ status }: { status: Status }) {
  return <span className={`tp-status ${status}`}>{STATUS_LABEL[status]}</span>;
}

const LOOP = [
  "Service reading",
  "Sharper model",
  "Better offers",
  "More dealers",
];

function Chip({ r, kind }: { r: Ref; kind: "stack" | "data" }) {
  const body = (
    <>
      {kind === "data" && <Database size={13} aria-hidden="true" />}
      {r.label}
      {r.url && (
        <ExternalLink size={12} aria-hidden="true" className="tp-ext" />
      )}
    </>
  );
  return r.url ? (
    <a
      className={`tp-chip ${kind}`}
      href={r.url}
      target="_blank"
      rel="noreferrer"
    >
      {body}
    </a>
  ) : (
    <span className={`tp-chip ${kind} own`}>{body}</span>
  );
}

function Flow({ p }: { p: Pillar }) {
  const cols: [string, string[]][] = [
    ["Data", p.flow.data],
    ["Models", p.flow.model],
    ["Output", p.flow.output],
  ];
  return (
    <div className="tp-flow">
      {cols.map(([title, items], i) => (
        <div key={title} className="tp-flow-step">
          <div className={`tp-flow-box tp-flow-${i}`}>
            <p className="tp-flow-title">{title}</p>
            <ul>
              {items.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </div>
          {i < cols.length - 1 && (
            <ArrowRight
              className="tp-flow-arrow"
              size={22}
              aria-hidden="true"
            />
          )}
        </div>
      ))}
    </div>
  );
}

function Flywheel() {
  const r = 92;
  return (
    <figure
      className="tp-loop"
      role="img"
      aria-label="Data flywheel: service reading, sharper model, better offers, more dealers, and back to more service readings"
    >
      <svg viewBox="-150 -150 300 300" aria-hidden="true">
        <defs>
          <marker
            id="tp-arrow"
            viewBox="0 0 10 10"
            refX="6"
            refY="5"
            markerWidth="7"
            markerHeight="7"
            orient="auto"
          >
            <path d="M0,0 L10,5 L0,10 z" fill="#2be3a1" />
          </marker>
        </defs>
        <circle
          r={r}
          fill="none"
          stroke="rgba(124,242,192,0.18)"
          strokeWidth="18"
        />
        {LOOP.map((_, i) => {
          const a0 = (i / LOOP.length) * Math.PI * 2 - Math.PI / 2 + 0.32;
          const a1 = ((i + 1) / LOOP.length) * Math.PI * 2 - Math.PI / 2 - 0.32;
          return (
            <path
              key={i}
              d={`M${r * Math.cos(a0)},${r * Math.sin(a0)} A${r},${r} 0 0 1 ${r * Math.cos(a1)},${r * Math.sin(a1)}`}
              fill="none"
              stroke="#2be3a1"
              strokeWidth="2.5"
              markerEnd="url(#tp-arrow)"
            />
          );
        })}
        <text textAnchor="middle" y="-4" className="tp-loop-core">
          Tekion
        </text>
        <text textAnchor="middle" y="16" className="tp-loop-sub">
          data flywheel
        </text>
      </svg>
      {LOOP.map((label, i) => {
        const a = (i / LOOP.length) * Math.PI * 2 - Math.PI / 2;
        return (
          <span
            key={label}
            className="tp-loop-node"
            style={{
              left: `${50 + 30.7 * Math.cos(a)}%`,
              top: `${50 + 30.7 * Math.sin(a)}%`,
            }}
          >
            {label}
          </span>
        );
      })}
    </figure>
  );
}

/** Presentation page: the technology plan for health, remaining life and price. */
export function TechPlan({ brand }: { brand: ReactNode }) {
  const [active, setActive] = useState(0);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const p = PILLARS[active];
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (active + step + PILLARS.length) % PILLARS.length;
    setActive(next);
    tabs.current[next]?.focus();
  };

  return (
    <div className="tp">
      <header className="tp-top">
        <div className="tp-top-inner">
          {brand}
          <Link to="/" className="tp-back">
            <ArrowLeft size={15} aria-hidden="true" /> Back to site
          </Link>
        </div>
      </header>

      <main>
        <section className="tp-hero">
          <h1>The technology behind VoltVault</h1>
          <p>
            Three questions a trade-in desk has to answer. One learning system
            answers them.
          </p>
          <div
            className="tp-tabs"
            role="tablist"
            aria-label="Technology areas"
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
                  <small>{x.output}</small>
                </span>
              </button>
            ))}
          </div>
        </section>

        <section
          className="tp-panel"
          role="tabpanel"
          id={`tp-panel-${p.id}`}
          aria-labelledby={`tp-tab-${p.id}`}
        >
          <h2 className="sr-only">{p.name}</h2>
          <Flow p={p} />
          <p className="tp-status-legend">
            <StatusChip status="shipped" /> runs in the app today.{" "}
            <StatusChip status="roadmap" /> is planned, not built.
          </p>
          <div className="tp-rows">
            <div className="tp-row tp-row-head" aria-hidden="true">
              <span>What</span>
              <span>Tech stack</span>
              <span>Trained on</span>
            </div>
            {p.rows.map((r) => (
              <div className={`tp-row ${r.status}`} key={r.what}>
                <div>
                  <StatusChip status={r.status} />
                  <h3>{r.what}</h3>
                  <p>{r.tech}</p>
                </div>
                <div className="tp-chips" aria-label="Tech stack">
                  {r.stack.length ? (
                    r.stack.map((s) => (
                      <Chip key={s.label} r={s} kind="stack" />
                    ))
                  ) : (
                    <span className="tp-none">Formula</span>
                  )}
                </div>
                <div className="tp-chips" aria-label="Trained on">
                  {r.data.map((d) => (
                    <Chip key={d.label} r={d} kind="data" />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="tp-shared">
          <div className="tp-shared-inner">
            <div>
              <h2>
                <Layers size={20} aria-hidden="true" /> Shared layer
              </h2>
              <ul className="tp-shared-list">
                {SHARED.map((s) => (
                  <li key={s.what}>
                    <span>
                      <StatusChip status={s.status} /> {s.what}
                    </span>
                    <div className="tp-chips">
                      {s.stack.map((x) => (
                        <Chip key={x.label} r={x} kind="stack" />
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
              <p className="tp-legend">
                <span className="tp-chip stack">Open-source</span>
                <span className="tp-chip data">
                  <Database size={13} aria-hidden="true" /> Dataset
                </span>
                <span className="tp-chip data own">
                  <Database size={13} aria-hidden="true" /> Dealer data via
                  Tekion
                </span>
              </p>
            </div>
            <Flywheel />
          </div>
        </section>
      </main>
    </div>
  );
}
