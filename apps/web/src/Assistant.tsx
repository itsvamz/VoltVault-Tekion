import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Bot, Loader2, Mic, Send, Sparkles, Square, X } from "lucide-react";
import { HELP, HELP_PHRASES, keywordRank, smallTalk } from "./assistant-kb";
import { dot, embed, recordAudio, transcribe, warmEmbedder } from "./ai-local";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Message = {
  role: "user" | "assistant";
  content: string;
  note?: string;
  suggest?: boolean;
};

const MIN_SIMILARITY = 0.35;

// Small models still emit **bold** now and then; render it instead of showing asterisks.
function Rich({ text }: { text: string }) {
  return (
    <>
      {text
        .replace(/^#+\s*/gm, "")
        .split(/\*\*(.+?)\*\*/g)
        .map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part))}
    </>
  );
}
let helpVectors: Promise<number[][]> | null = null;

async function searchHelp(
  query: string,
): Promise<{ i: number; score: number }[]> {
  try {
    helpVectors ??= embed(HELP_PHRASES.map((p) => p.text));
    const [docs, [q]] = await Promise.all([helpVectors, embed([query])]);
    // An entry scores as its best-matching phrasing.
    const best = new Map<number, number>();
    docs.forEach((d, k) => {
      const i = HELP_PHRASES[k].i;
      best.set(i, Math.max(best.get(i) ?? -1, dot(d, q)));
    });
    return [...best]
      .map(([i, score]) => ({ i, score }))
      .filter((r) => r.score >= MIN_SIMILARITY)
      .sort((a, b) => b.score - a.score);
  } catch {
    helpVectors = null;
    return keywordRank(query).filter((r) => r.score >= 0.4);
  }
}

/** Microphone button: records, transcribes on-device with Whisper, returns the text. */
export function VoiceButton({
  onText,
  label = "Dictate",
}: {
  onText: (text: string) => void;
  label?: string;
}) {
  const rec = useRef<{ stop: () => void } | null>(null);
  // Transcription finishes later; always hand the text to the latest callback.
  const latest = useRef(onText);
  latest.current = onText;
  const [state, setState] = useState<"idle" | "recording" | "working">("idle");
  const [status, setStatus] = useState("");

  async function start() {
    setStatus("");
    try {
      const r = await recordAudio();
      rec.current = r;
      setState("recording");
      const samples = await r.done;
      setState("working");
      setStatus("Transcribing on this device…");
      const text = await transcribe(samples, (p) =>
        setStatus(`Loading speech model… ${p}%`),
      );
      setStatus(text ? "" : "No speech detected. Try again closer to the mic.");
      if (text) latest.current(text);
    } catch (e) {
      setStatus(
        (e as Error).name === "NotAllowedError"
          ? "Microphone permission was denied."
          : "Voice input isn't available here. Type instead.",
      );
    } finally {
      rec.current = null;
      setState("idle");
    }
  }

  return (
    <span className="voice">
      <button
        type="button"
        className={"voice-btn" + (state === "recording" ? " recording" : "")}
        disabled={state === "working"}
        onClick={() => (state === "recording" ? rec.current?.stop() : start())}
        aria-label={state === "recording" ? "Stop recording" : label}
        title={
          state === "recording"
            ? "Stop recording"
            : label + " (Whisper, on-device)"
        }
      >
        {state === "working" ? (
          <Loader2 size={16} className="spin" />
        ) : state === "recording" ? (
          <Square size={14} />
        ) : (
          <Mic size={16} />
        )}
      </button>
      {status && (
        <small className="voice-status" role="status">
          {status}
        </small>
      )}
    </span>
  );
}

/** Opens the assistant from anywhere on the page, optionally asking a question. */
export function askAssistant(question?: string) {
  window.dispatchEvent(new CustomEvent("voltvault-ask", { detail: question }));
}

export function Assistant({
  api,
  startOpen = false,
  firstQuestion,
}: {
  api: Api;
  startOpen?: boolean;
  firstQuestion?: string;
}) {
  const loc = useLocation();
  const [open, setOpen] = useState(startOpen);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const end = useRef<HTMLDivElement>(null);
  const askRef = useRef<(text: string) => void>(() => {});

  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api("/session"),
    retry: false,
  });
  const signedIn = !!session.data;
  const ai = useQuery({
    queryKey: ["ai-status"],
    queryFn: () =>
      api<{ chat: boolean; chat_model: string | null }>("/ai/status"),
    enabled: signedIn,
    staleTime: 60_000,
  });
  const vehicle = signedIn
    ? loc.pathname.match(/^\/vehicles\/([^/]+)$/)?.[1]
    : undefined;

  useEffect(() => {
    if (open)
      warmEmbedder((p) => setLoading(p < 100 ? p : null))
        .then(() => setLoading(null))
        .catch(() => setLoading(null));
  }, [open]);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView.
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, busy]);

  useEffect(() => {
    const onAsk = (e: Event) => {
      setOpen(true);
      const q = (e as CustomEvent<string | undefined>).detail;
      if (q) setTimeout(() => askRef.current(q), 0);
    };
    window.addEventListener("voltvault-ask", onAsk);
    return () => window.removeEventListener("voltvault-ask", onAsk);
  }, []);

  // Loaded on first use (see AssistantLauncher): answer the question that opened it.
  useEffect(() => {
    if (firstQuestion) setTimeout(() => askRef.current(firstQuestion), 0);
  }, [firstQuestion]);

  if (loc.pathname.startsWith("/r/")) return null;

  const starters = vehicle
    ? [
        "Summarize this battery",
        "When will it reach 80%?",
        "Is the battery warranty transferable?",
      ]
    : signedIn
      ? [
          "Which battery should we test next?",
          "How much CO₂e are we keeping in use?",
          "How do I add a reading?",
        ]
      : [
          "What does the circularity planner do?",
          "What is the Bayesian forecast?",
          "Which AI models does VoltVault use?",
        ];

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const history = [...messages, { role: "user" as const, content: question }];
    setMessages(history);
    setInput("");
    const quick = smallTalk(question);
    if (quick) {
      setMessages([
        ...history,
        { role: "assistant", content: quick, suggest: true },
      ]);
      return;
    }
    setBusy(true);
    try {
      const hits = await searchHelp(question);
      const help = hits
        .slice(0, 2)
        .map((h) => HELP[h.i].q + "\n" + HELP[h.i].a);
      if (signedIn && ai.data?.chat) {
        const r = await api<{
          status: string;
          reply?: string;
          model?: string;
          grounded?: boolean;
          scope?: "vehicle" | "fleet";
        }>("/chat", {
          messages: history
            .slice(-10)
            .map(({ role, content }) => ({ role, content })),
          vehicle,
          help,
        });
        if (r.status === "ok" && r.reply) {
          setMessages([
            ...history,
            {
              role: "assistant",
              content: r.reply,
              note: `${r.model}${r.scope === "fleet" ? " · uses live fleet figures" : r.grounded ? " · uses this vehicle's figures" : ""}`,
            },
          ]);
          return;
        }
      }
      const best = hits[0];
      setMessages([
        ...history,
        best
          ? {
              role: "assistant",
              content: HELP[best.i].a,
              note: "From the help guide · MiniLM search",
            }
          : {
              role: "assistant",
              content:
                "I'm not sure about that one. I can explain how VoltVault works: readings, the battery forecast, warranty, buyer reports and roles. Try rephrasing, or tap a suggestion below.",
              note: signedIn
                ? "No chat model is configured"
                : "Sign in for vehicle-specific answers",
              suggest: true,
            },
      ]);
    } catch {
      setMessages([
        ...history,
        {
          role: "assistant",
          content: "Something went wrong. Please try again.",
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  askRef.current = ask;

  return (
    <div
      className={
        "assistant-dock" +
        (signedIn ? " in-app" : "") +
        (loc.pathname.startsWith("/service/") ? " on-capture" : "")
      }
    >
      {open && (
        <section className="assistant-panel" aria-label="VoltVault Assistant">
          <header>
            <Bot size={18} />
            <div>
              <strong>VoltVault Assistant</strong>
              <small>
                {ai.data?.chat
                  ? `Open model: ${ai.data.chat_model}`
                  : "Help guide · runs in your browser"}
              </small>
            </div>
            <button
              type="button"
              className="assistant-close"
              onClick={() => setOpen(false)}
              aria-label="Close assistant"
            >
              <X size={16} />
            </button>
          </header>
          <div className="assistant-log" aria-live="polite">
            {messages.length === 0 && (
              <div className="assistant-empty">
                <p>
                  {vehicle
                    ? "Ask about this vehicle's battery, forecast or warranty."
                    : "Ask how VoltVault works."}
                </p>
                <div className="assistant-chips">
                  {starters.map((s) => (
                    <button key={s} type="button" onClick={() => ask(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={"assistant-msg from-" + m.role}>
                <p>
                  <Rich text={m.content} />
                </p>
                {m.note && <small>{m.note}</small>}
                {m.suggest && i === messages.length - 1 && !busy && (
                  <div className="assistant-chips">
                    {starters.map((s) => (
                      <button key={s} type="button" onClick={() => ask(s)}>
                        {s}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {busy && (
              <div className="assistant-msg from-assistant">
                <p className="assistant-typing">
                  <Loader2 size={14} className="spin" /> Thinking…
                </p>
              </div>
            )}
            {loading !== null && (
              <small className="assistant-loading">
                Loading help model… {loading}%
              </small>
            )}
            <div ref={end} />
          </div>
          <form
            className="assistant-input"
            onSubmit={(e) => {
              e.preventDefault();
              ask(input);
            }}
          >
            <VoiceButton label="Ask by voice" onText={(t) => ask(t)} />
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask a question…"
              aria-label="Message"
              maxLength={2000}
            />
            <button
              type="submit"
              className="assistant-send"
              disabled={busy || !input.trim()}
              aria-label="Send"
            >
              <Send size={16} />
            </button>
          </form>
          <p className="assistant-foot">
            Explains the app's figures; it doesn't make warranty or pricing
            decisions.
          </p>
        </section>
      )}
      <button
        type="button"
        className={"assistant-fab" + (open ? "" : " extended")}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-label={open ? "Close assistant" : "Ask AI"}
      >
        {open ? (
          <X size={22} />
        ) : (
          <>
            <Sparkles size={18} />
            <span>Ask AI</span>
          </>
        )}
      </button>
    </div>
  );
}
