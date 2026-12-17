import type { ReactNode } from "react";
import {
  BadgeDollarSign,
  BatteryCharging,
  Camera,
  Car,
  FileText,
  Hourglass,
  Search,
  Send,
  ShieldOff,
  UserCheck,
} from "lucide-react";
import * as F from "./facts";
import type { Registry } from "./TechPlan";

/** One picture per Technology tab. Figures come from the model registry or facts.ts. */

type Icon = typeof Car;

function Flow({ steps }: { steps: [Icon, string, string, boolean?][] }) {
  return (
    <ol className="tv-flow">
      {steps.map(([Icon, title, text, person]) => (
        <li key={title} className={person ? "person" : undefined}>
          <span className="tv-icon">
            <Icon size={22} aria-hidden="true" />
          </span>
          <strong>{title}</strong>
          <small>{text}</small>
        </li>
      ))}
    </ol>
  );
}

function Figure({ title, children }: { title: string; children: ReactNode }) {
  return (
    <figure className="tv-fig">
      <figcaption>{title}</figcaption>
      {children}
    </figure>
  );
}

function HealthVisual({ reg }: { reg?: Registry }) {
  const h = reg?.models.find((m) => m.id === "H")?.held_out;
  const r = reg?.models.find((m) => m.id === "reading_correction")?.held_out;
  const fleet = reg?.models
    .find((m) => m.id === "H")
    ?.baselines.find((b) => b.label === "Fleet-average curve");
  const bars: [string, number, boolean][] =
    h && r && fleet
      ? [
          ["Guess from the fleet average", fleet.mean_abs_error, false],
          ["Our model, age and mileage only", h.mean_abs_error, true],
          ["Our model with a battery reading", r.mean_abs_error, true],
        ]
      : [];
  const inside = h ? Math.round(h.coverage * 100) : 0;
  return (
    <>
      <Flow
        steps={[
          [Car, "Car details", "Age, mileage, pack size"],
          [Camera, "Battery reading", "Optional, from a photo or tool"],
          [BatteryCharging, "Health range", "A range, not one guess"],
        ]}
      />
      {h && bars.length > 0 && (
        <div className="tv-pair">
          <Figure title="How far off is each method? Shorter is better.">
            {bars.map(([label, v, ours]) => (
              <div key={label} className={ours ? "tv-bar ours" : "tv-bar"}>
                <span>{label}</span>
                <b>{v.toFixed(2)} points</b>
                <i style={{ width: `${(v / bars[0][1]) * 100}%` }} />
              </div>
            ))}
          </Figure>
          <Figure title="How often is our range right?">
            <div className="tv-dots-row">
              <div className="tv-dots" aria-hidden="true">
                {Array.from({ length: 100 }, (_, i) => (
                  <i key={i} className={i < inside ? "in" : undefined} />
                ))}
              </div>
              <p>
                <b>{inside} in 100</b>
                test cars were inside our range, without a battery reading. The
                target is {F.RANGE_TARGET_PCT}.
              </p>
            </div>
          </Figure>
        </div>
      )}
    </>
  );
}

function LifeVisual({ reg }: { reg?: Registry }) {
  const h = reg?.models.find((m) => m.id === "L")?.held_out;
  return (
    <>
      <Flow
        steps={[
          [BatteryCharging, "Health today", "From the health model"],
          [Search, "Past readings", "Show how fast it is ageing"],
          [Hourglass, "Years left", "Until 80% and 70% health"],
        ]}
      />
      <div className="tv-pair wide">
        <Figure title="How we read years left. Example shape, not a real car.">
          <svg
            viewBox="0 0 560 250"
            role="img"
            aria-label="Battery health falls over time. The forecast range widens after today and crosses the 80% line, which gives the years left."
          >
            <path d="M250 85 L520 120 L520 215 L250 101 Z" className="band" />
            <path d="M50 36 L250 92 L520 167" className="line" />
            <path d="M50 128 H535 M50 174 H535" className="limit" />
            <path d="M250 22 V222" className="today" />
            {[
              [100, 52],
              [160, 65],
              [215, 84],
            ].map(([x, y]) => (
              <circle key={x} cx={x} cy={y} r="6" className="dot" />
            ))}
            <path d="M250 222 H380" className="span" />
            <circle cx="380" cy="128" r="7" className="cross" />
            <path d="M380 135 V222" className="drop" />
            <text x="42" y="40" textAnchor="end">
              100%
            </text>
            <text x="42" y="133" textAnchor="end">
              80%
            </text>
            <text x="42" y="179" textAnchor="end">
              70%
            </text>
            <text x="250" y="16" textAnchor="middle">
              Today
            </text>
            <text x="315" y="242" textAnchor="middle" className="strong">
              Years left
            </text>
            <text x="112" y="36">
              Past readings
            </text>
            <text x="440" y="100">
              Likely range
            </text>
          </svg>
        </Figure>
        {h?.inside != null && h.rows && (
          <Figure title="How well is it tested so far?">
            <div className="tv-cars" aria-hidden="true">
              {Array.from({ length: h.rows }, (_, i) => (
                <Car
                  key={i}
                  size={30}
                  className={i < h.inside! ? "in" : undefined}
                />
              ))}
            </div>
            <p>
              <b>
                {h.inside} of {h.rows} cars
              </b>
              landed inside our range. This is early evidence, so we show it as
              a forecast and not a promise.
            </p>
          </Figure>
        )}
      </div>
    </>
  );
}

function PriceVisual() {
  const perPoint = Math.round((F.EXAMPLE_PACK_KWH * F.PACK_COST_PER_KWH) / 100);
  const money = (n: number) => `$${Math.abs(n).toLocaleString("en-US")}`;
  return (
    <>
      <Flow
        steps={[
          [BatteryCharging, "This car's battery", "Health in 3 years"],
          [Car, "A typical car", "Same age and mileage"],
          [ShieldOff, "Risk of a new pack", "Only if no warranty pays"],
          [BadgeDollarSign, "The difference", "Turned into dollars"],
        ]}
      />
      <div className="tv-pair">
        <Figure title="What is 1% of battery health worth? Chevrolet Bolt EV.">
          <div className="tv-sum">
            <span>
              <b>{F.EXAMPLE_PACK_KWH} kWh</b>
              battery
            </span>
            <em>×</em>
            <span>
              <b>${F.PACK_COST_PER_KWH}</b>
              per kWh
            </span>
            <em>÷</em>
            <span>
              <b>100</b>
              points
            </span>
            <em>=</em>
            <span className="total">
              <b>${perPoint}</b>
              for each 1%
            </span>
          </div>
        </Figure>
        <Figure title="What that does to an offer">
          <div className="tv-scale">
            <span className="less">
              <b>−{money(perPoint * 5)}</b>5 points worse than typical
            </span>
            <span>
              <b>$0</b>typical battery
            </span>
            <span className="more">
              <b>+{money(perPoint * 5)}</b>5 points better than typical
            </span>
          </div>
        </Figure>
      </div>
    </>
  );
}

function AgentVisual() {
  return (
    <Flow
      steps={[
        [Search, "Gather", "Car record and readings"],
        [Camera, "Read screen", "If there is a photo"],
        [BatteryCharging, "Health", "Asks the health model"],
        [Hourglass, "Life", "Asks the life forecast"],
        [BadgeDollarSign, "Price", "Asks the pricing rule"],
        [FileText, "Explain", "Writes the reasons"],
        [UserCheck, "Approve", "A person decides", true],
        [Send, "Send", "Only after approval"],
      ]}
    />
  );
}

export function TechVisual({
  id,
  reg,
}: {
  id: "H" | "L" | "P" | "agent";
  reg?: Registry;
}) {
  return (
    <div className="tv" data-testid={`visual-${id}`}>
      {id === "H" && <HealthVisual reg={reg} />}
      {id === "L" && <LifeVisual reg={reg} />}
      {id === "P" && <PriceVisual />}
      {id === "agent" && <AgentVisual />}
    </div>
  );
}
