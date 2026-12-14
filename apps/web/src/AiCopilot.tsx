import { Link } from "react-router-dom";
import { How } from "./explain";
import { useQuery } from "@tanstack/react-query";
import { Area, AreaChart, ResponsiveContainer } from "recharts";
import {
  ArrowRight,
  Crosshair,
  Leaf,
  MessageCircle,
  Recycle,
  Sparkles,
  TrendingDown,
} from "lucide-react";
import { askAssistant } from "./Assistant";
import type { PackPlan } from "./Circularity";
import { AgentDrafts } from "./AgentAppraisal";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Plan = {
  as_of: string;
  packs: number;
  horizon_years: number;
  counts: {
    keep: number;
    disclose: number;
    second_life: number;
    measure_first: number;
    borderline: number;
  };
  embodied_t_co2e_in_use: number[];
  mwh_in_use: number[];
  measure_next: string[];
  pipeline: { year: number; mwh: number; packs: number }[];
  items: PackPlan[];
};

const QUESTIONS = [
  "Which battery should we test next?",
  "How much CO₂e are we keeping in use?",
];

/** Dashboard panel: what the AI decided across the whole fleet, before anyone opens a tab. */
export function AiCopilot({ api, role }: { api: Api; role: string }) {
  const q = useQuery({
    queryKey: ["circularity"],
    queryFn: () => api<Plan>("/circularity"),
  });
  const ai = useQuery({
    queryKey: ["ai-status"],
    queryFn: () =>
      api<{
        vision: boolean;
        model: string | null;
        chat: boolean;
        chat_model: string | null;
      }>("/ai/status"),
    staleTime: 60_000,
  });
  if (q.isPending)
    return (
      <section className="ai-copilot is-loading" aria-busy="true">
        <Sparkles size={16} /> AI copilot is analysing the fleet…
      </section>
    );
  if (!q.data) return null;
  const d = q.data;
  const byId = Object.fromEntries(d.items.map((i) => [i.id, i]));
  const queue = d.measure_next
    .slice(0, 3)
    .map((id) => byId[id])
    .filter(Boolean);
  const kept = d.counts.keep + d.counts.disclose;
  const last = d.pipeline.at(-1);
  const canCapture = role !== "sales";
  const models = [
    "Health model (trained on real EVs)",
    "Bayesian forecast",
    "Value of information",
    ai.data?.chat_model ? `${ai.data.chat_model} (chat)` : "MiniLM help search",
    "Whisper voice",
    ai.data?.vision ? "Vision OCR" : "Tesseract.js OCR",
  ];
  const share = (n: number) => `${(n / Math.max(1, d.packs)) * 100}%`;

  return (
    <section className="ai-copilot" aria-labelledby="ai-copilot-title">
      <header className="ai-copilot-head">
        <div>
          <h2 id="ai-copilot-title">
            <Sparkles size={16} className="ai-title-icon" /> AI recommendations
            for {d.packs} packs
          </h2>
          <p>
            Calculated from confirmed readings. Your team makes the final call.
          </p>
        </div>
        <ul className="ai-models" aria-label="Models in use">
          {models.map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
      </header>

      <div className="ai-copilot-grid">
        <article className="ai-tile">
          <h3>
            <Crosshair size={16} /> Test these next
          </h3>
          <span className="how-corner">
            <How k="value_of_reading" />
          </span>
          {queue.length === 0 ? (
            <p className="ai-muted">
              Every route is settled by current evidence.
            </p>
          ) : (
            <ol className="ai-queue">
              {queue.map((i, n) => (
                <li key={i.id}>
                  <span className="ai-rank">{n + 1}</span>
                  <div>
                    <strong>
                      {i.year} {i.model}
                    </strong>
                    <small>
                      {i.stock} · +{Math.round(i.value_of_reading * 100)} pts
                      confidence
                      {i.route_change_chance != null &&
                        ` · ${Math.round(i.route_change_chance * 100)}% may reroute`}
                    </small>
                  </div>
                  <Link
                    className="ai-go"
                    to={
                      canCapture
                        ? "/service/" + i.id + "/capture"
                        : "/vehicles/" + i.id
                    }
                    aria-label={
                      (canCapture ? "Capture a reading for " : "Open ") +
                      `${i.year} ${i.model} ${i.stock}`
                    }
                  >
                    <ArrowRight size={15} />
                  </Link>
                </li>
              ))}
            </ol>
          )}
          <p className="ai-why">
            Ranked by how much one diagnostic reading would firm up the routing
            decision.
          </p>
        </article>

        <article className="ai-tile">
          <h3>
            <Recycle size={16} /> Circularity
          </h3>
          <span className="how-corner">
            <How k="route" />
          </span>
          <div className="ai-big">
            <strong>
              {Math.round(d.embodied_t_co2e_in_use[0])}–
              {Math.round(d.embodied_t_co2e_in_use[1])} t
            </strong>
            <span>CO₂e of manufacturing footprint kept in use</span>
          </div>
          <div
            className="ai-routes"
            role="img"
            aria-label={`${kept} retail, ${d.counts.measure_first} worth measuring, ${d.counts.borderline} borderline, ${d.counts.second_life} second life`}
          >
            <span style={{ width: share(kept), background: "#0e7a55" }} />
            <span
              style={{
                width: share(d.counts.measure_first),
                background: "#c58a1c",
              }}
            />
            <span
              style={{
                width: share(d.counts.borderline),
                background: "#c9d1cd",
              }}
            />
            <span
              style={{
                width: share(d.counts.second_life),
                background: "#2f5bb7",
              }}
            />
          </div>
          <ul className="ai-legend">
            <li>
              <i style={{ background: "#0e7a55" }} /> {kept} kept on the road
            </li>
            <li>
              <i style={{ background: "#c58a1c" }} /> {d.counts.measure_first}{" "}
              worth measuring
            </li>
            <li>
              <i style={{ background: "#c9d1cd" }} /> {d.counts.borderline}{" "}
              borderline
            </li>
            <li>
              <i style={{ background: "#2f5bb7" }} /> {d.counts.second_life}{" "}
              second life
            </li>
          </ul>
          <Link className="ai-link" to="/circularity">
            Open the circularity planner
          </Link>
        </article>

        <article className="ai-tile">
          <h3>
            <TrendingDown size={16} /> Second-life supply
          </h3>
          <span className="how-corner">
            <How k="second_life" />
          </span>
          {last && (
            <div className="ai-big">
              <strong>≈{last.mwh} MWh</strong>
              <span>
                from ~{Math.round(last.packs)} packs below 70% by {last.year}
              </span>
            </div>
          )}
          <div className="ai-spark" aria-hidden="true">
            <ResponsiveContainer width="100%" height={70}>
              <AreaChart
                data={d.pipeline}
                margin={{ top: 4, right: 0, bottom: 0, left: 0 }}
              >
                <defs>
                  <linearGradient id="aiSpark" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#2f5bb7" stopOpacity={0.18} />
                    <stop offset="100%" stopColor="#2f5bb7" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <Area
                  dataKey="mwh"
                  stroke="#2f5bb7"
                  strokeWidth={2}
                  fill="url(#aiSpark)"
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
          <p className="ai-why">
            <Leaf size={12} /> Line up storage and recycling partners before
            packs arrive.
          </p>
        </article>
        {role === "manager" && <AgentDrafts api={api} />}
      </div>

      <footer className="ai-copilot-foot">
        <button type="button" className="ai-ask" onClick={() => askAssistant()}>
          <MessageCircle size={16} /> Ask VoltVault AI
        </button>
        {QUESTIONS.map((question) => (
          <button
            key={question}
            type="button"
            className="ai-chip"
            onClick={() => askAssistant(question)}
          >
            {question}
          </button>
        ))}
      </footer>
    </section>
  );
}
