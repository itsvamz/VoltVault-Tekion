import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Info, X } from "lucide-react";
import * as F from "./facts";

/** One entry per number the app shows: what it means, how it is calculated, from what, how good. */
export type Explanation = {
  title: string;
  means: string;
  how: string;
  data: string;
  accuracy: string;
  code: string;
  shown: string;
};

export const EXPLAIN = {
  measured_health: {
    title: "Battery health from readings",
    means: "The health range this pack's own confirmed readings support.",
    how: "Confirmed usable-capacity readings on the current pack. Each source gets an allowance (diagnostic tool ±2, dashboard ±3, typed ±4). Same-day readings count once; conflicts are flagged, not averaged away.",
    data: "This vehicle's confirmed readings.",
    accuracy:
      "An evidence range, not a prediction. It widens when readings are old, few or in conflict.",
    code: "domain.py · assess()",
    shown: "Vehicle page",
  },
  model_health: {
    title: "Health model estimate",
    means:
      "Best estimate of health today and in the next two years, with an 80% range.",
    how: "Starts from what age, mileage and pack size predict, then a Bayesian line fit updates it with every confirmed reading. Dashboard readings are corrected for the bias learned from real cars.",
    data: `Trained on ${F.MODEL_CARS.toLocaleString("en-US")} real used EVs with independent battery tests (Zenodo, CC BY 4.0); ${F.HELD_OUT_CARS} held out for testing.`,
    accuracy: `On ${F.HELD_OUT_LABEL}: ${F.ERROR_NO_READING.toFixed(2)} points average error from age and mileage alone (95% CI ${F.ERROR_NO_READING_CI.join("–")}), ${F.ERROR_WITH_READING.toFixed(2)} with the car's own reading (${F.ERROR_WITH_READING_CI.join("–")}). Not yet validated on US cars.`,
    code: "health_model.py, forecast.py",
    shown: "Vehicle page",
  },
  model_drift: {
    title: "Model health",
    means:
      "Whether Model H still predicts real battery tests as well as it did when tested.",
    how: "For each real confirmed battery test (an independent test or a measured capacity, not the car's own BMS value), Model H's estimate from age and mileage at that date. Over the latest 200 tests: the share inside its 80% range and the average error. Alerts below 75% coverage or above 120% of the reference error.",
    data:
      "This dealer's confirmed battery tests with real provenance; demo and synthetic readings are left out. The reference is the " +
      F.HELD_OUT_LABEL +
      " until a locked US test exists.",
    accuracy:
      "No figure is shown until real tests exist, and with few tests it is uncertain. Demo readings only appear in a separate pipeline test, which is not model performance.",
    code: "ml/drift.py, scripts/ml/nightly.py",
    shown: "Sources",
  },
  agent_appraisal: {
    title: "AI appraisal",
    means:
      "One draft offer from the health model, the life forecast and the pricing rule, waiting for a manager's decision.",
    how: "A LangGraph workflow: gather the record and readings, read any saved screen photo, call Model H, the life forecast and the pricing rule, draft the explanation, then pause. Approve writes the decision and the Tekion outbox entry. Edit or reject goes back to pricing with your reason. With no confirmed reading it adds a capture task instead.",
    data: "This dealer's vehicle record, confirmed readings and pricing policy. A language model, if one is configured, sees only the tool outputs.",
    accuracy:
      "The agent computes no numbers. Every number in the explanation must match a tool output, or the fixed template is used. The run says which method gave the life and the price: today the forecast and the pricing rule.",
    code: "agent/graph.py, agent/tools.py, agent/explain.py",
    shown: "Appraisal desk, dashboard",
  },
  remaining_life: {
    title: "Projected usable life",
    means:
      "How long until the pack reaches 80% (retail confidence) and 70% (warranty floor).",
    how: "When the Bayesian forecast's 80% range reaches each level. The forecast weighs this pack's readings against what its age and mileage predict, so a few noisy readings cannot swing it. The pack's own slope is shown only as an observed trend, once its readings span 2 years with no conflicts. Miles come from the car's observed annual mileage.",
    data: "This vehicle's confirmed readings and odometer, and the health model's expected ageing for its age and mileage.",
    accuracy:
      "Tested on 9 cars with repeat capacity tests; the result is under 'How this forecast works' on the vehicle page. Nine cars cannot prove accuracy. Real packs can age faster late in life, so treat long horizons as a guide. A newer version, with wear rates learned from used EVs, waits until it passes the selection rule.",
    code: "forecast.py · crossings(), domain.py · remaining_life()",
    shown: "Vehicle page, buyer report",
  },
  battery_adjustment: {
    title: "Battery adjustment",
    means: "How much this battery moves the offer compared with a typical one.",
    how: "Two parts, each compared with a typical car of the same age and mileage: capacity lost in 3 years (90% range, down to 70%) × value of one health point, and the chance of falling below 70% without warranty cover × the cost of a new pack. Capped by dealer policy. Thin evidence widens the range.",
    data: "Health model forecast as a 90% range; pack kWh (EPA); pack replacement cost per kWh from dealer policy (BNEF's $108/kWh pack price is a lower bound) or the dealer's own sales.",
    accuracy:
      "Not yet evaluated on trade-ins. Uses dealer policy until 300 measured sales are imported and calibrated.",
    code: "pricing.py · battery_pricing()",
    shown: "Appraisal desk",
  },
  value_per_point: {
    title: "Value of one health point",
    means:
      "Dollars one percentage point of battery health is worth on this car.",
    how: "With 300+ of the dealer's closed EV sales with measured health: least-squares fit of price on age, mileage, model and health, with a model's own offset only after 50 sales of that model. Otherwise pack kWh × replacement cost per kWh ÷ 100.",
    data: "Tekion closed deals (CSV import) or BNEF pack price × EPA pack size.",
    accuracy: "The market rate is used only when its 80% range excludes zero.",
    code: "calibration.py, pricing.py",
    shown: "Appraisal desk, Sources",
  },
  suggested_appraisal: {
    title: "Suggested appraisal",
    means: "The offer range the desk is recommended to make.",
    how: "Starting dealer value + battery adjustment − uncertainty reserve (the reserve applies only when evidence is limited).",
    data: "Starting value (dealer or Tekion inventory), battery adjustment, policy reserve.",
    accuracy:
      "A recommendation. The manager accepts or overrides with a reason, and both are recorded.",
    code: "domain.py · appraisal()",
    shown: "Appraisal desk",
  },
  warranty: {
    title: "Battery warranty headroom",
    means: "Time and miles left under the manufacturer's battery warranty.",
    how: "Applies the reviewed OEM warranty rule (years, miles, capacity floor) from the in-service date and odometer. Unknown inputs stay unknown.",
    data: "Manufacturer warranty documents; vehicle in-service date and odometer.",
    accuracy:
      "Rule-based. Not a warranty determination: the OEM decides claims.",
    code: "warranty.py · coverage()",
    shown: "Vehicle page, Warranty tab",
  },
  route: {
    title: "Next-life route",
    means:
      "Chance the pack suits retail, retail with disclosure, or a second-life route over 3 years.",
    how: "Reads the health forecast's probability of staying above 80% and above 70% at the end of the horizon.",
    data: "Health model forecast for this pack.",
    accuracy: "As good as the forecast. A person decides each vehicle's route.",
    code: "circularity.py · plan()",
    shown: "Dashboard, Circularity, vehicle page",
  },
  value_of_reading: {
    title: "Test these next",
    means:
      "Packs where one more diagnostic reading would most change the decision.",
    how: "Value of information: simulates the reading before it is taken and measures how much it raises confidence in the route. Queued at 5+ points.",
    data: "Health model forecast and each source's reading allowance.",
    accuracy: "Empty when every route is already settled by current evidence.",
    code: "circularity.py",
    shown: "Dashboard, Circularity",
  },
  second_life: {
    title: "Second-life supply",
    means: "Battery capacity (MWh) expected to fall below 70% each year.",
    how: "Each pack's forecast probability of crossing 70%, by year, times its capacity, summed over the fleet.",
    data: "Health model forecasts; pack kWh (EPA).",
    accuracy:
      "A planning range for storage or recycling partners, not a commitment.",
    code: "circularity.py · fleet()",
    shown: "Dashboard, Circularity",
  },
  embodied_co2: {
    title: "Embodied CO₂e kept in use",
    means:
      "Manufacturing emissions already spent on packs that stay on the road.",
    how: "Pack kWh × 61–106 kg CO₂e per kWh, for retail-routed packs.",
    data: "IVL Swedish Environmental Research Institute (2019); pack kWh (EPA).",
    accuracy: "A footprint kept in use, not avoided emissions.",
    code: "circularity.py",
    shown: "Dashboard, Circularity",
  },
  backtest: {
    title: "Forecast backtest",
    means: "How often the forecast's range held a reading it was not shown.",
    how: "Hides each demo pack's latest reading, refits on earlier ones and checks the hidden reading.",
    data: "Synthetic demo fleet.",
    accuracy: "A method check. Real-car accuracy is in the health model card.",
    code: "forecast.py · backtest()",
    shown: "Sources",
  },
  ocr: {
    title: "Reading from a photo",
    means: "A health value proposed from a diagnostic-screen photo.",
    how: "Qwen3-VL (vision model) or Tesseract.js OCR proposes the value; charge level is rejected as health. A technician confirms it.",
    data: "The uploaded photo.",
    accuracy: "Never used until a person confirms it.",
    code: "adapters/vision_ai.py, vision.ts",
    shown: "Capture",
  },
} satisfies Record<string, Explanation>;

export type ExplainKey = keyof typeof EXPLAIN;

/** Small "How?" button that opens what a number means and how it is calculated. */
export function How({
  k,
  align = "end",
  note,
}: {
  k: ExplainKey;
  align?: "start" | "end";
  /** Live context for this panel, e.g. "120 of 300 measured sales so far". */
  note?: string;
}) {
  const e = EXPLAIN[k];
  const [open, setOpen] = useState(false);
  const id = useId();
  const box = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLSpanElement>(null);
  // Keep the popover inside the window: nudge it sideways if it would spill off an edge.
  useLayoutEffect(() => {
    const el = pop.current;
    if (!open || !el) return;
    el.style.translate = "";
    const r = el.getBoundingClientRect();
    const pad = 12;
    const shift =
      r.right > innerWidth - pad
        ? innerWidth - pad - r.right
        : r.left < pad
          ? pad - r.left
          : 0;
    if (shift) el.style.translate = `${shift}px 0`;
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const close = (ev: MouseEvent | KeyboardEvent) => {
      if (ev instanceof KeyboardEvent) {
        if (ev.key === "Escape") {
          setOpen(false);
          button.current?.focus();
        }
      } else if (box.current && !box.current.contains(ev.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  return (
    <span className="how" ref={box}>
      <button
        ref={button}
        type="button"
        className="how-btn"
        aria-expanded={open}
        aria-controls={id}
        aria-label={`How is ${e.title.toLowerCase()} calculated?`}
        onClick={() => setOpen((x) => !x)}
      >
        <Info size={13} aria-hidden="true" /> How?
      </button>
      {open && (
        <span
          ref={pop}
          className={`how-pop ${align}`}
          id={id}
          role="dialog"
          aria-label={e.title}
        >
          <span className="how-head">
            <strong>{e.title}</strong>
            <button
              type="button"
              className="how-close"
              aria-label="Close"
              onClick={() => setOpen(false)}
            >
              <X size={14} aria-hidden="true" />
            </button>
          </span>
          <span className="how-row">
            <small>Means</small>
            {e.means}
          </span>
          <span className="how-row">
            <small>Calculated</small>
            {e.how}
          </span>
          <span className="how-row">
            <small>Data</small>
            {e.data}
          </span>
          <span className="how-row">
            <small>Accuracy</small>
            {e.accuracy}
          </span>
          {note && (
            <span className="how-row">
              <small>Now</small>
              {note}
            </span>
          )}
          <span className="how-code">{e.code}</span>
        </span>
      )}
    </span>
  );
}

/** Overview: every number in the app, where it appears and where it is calculated. */
export function CalcMap() {
  return (
    <section
      className="card calc-map"
      id="calc-map"
      aria-labelledby="calc-map-title"
    >
      <h2 id="calc-map-title">Where every number comes from</h2>
      <p className="muted small">
        Each number in the app has a “How?” button with the same details.
      </p>
      <div className="calc-map-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Number</th>
              <th scope="col">Shown on</th>
              <th scope="col">Calculated</th>
              <th scope="col">Data</th>
              <th scope="col">Code</th>
            </tr>
          </thead>
          <tbody>
            {Object.values(EXPLAIN).map((e) => (
              <tr key={e.title}>
                <th scope="row">{e.title}</th>
                <td>{e.shown}</td>
                <td>{e.how}</td>
                <td>{e.data}</td>
                <td>
                  <code>{e.code}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
