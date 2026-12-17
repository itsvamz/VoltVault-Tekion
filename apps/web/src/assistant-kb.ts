// Help guide the assistant searches with sentence embeddings. Keep answers true to the app:
// they are shown verbatim when no chat model is configured.

// `also` lists everyday phrasings; each is matched on its own so casual questions still land.
export type HelpEntry = { q: string; a: string; also?: string[] };

export const HELP: HelpEntry[] = [
  {
    q: "What is VoltVault and what does it do?",
    a: "VoltVault turns EV battery evidence into a trade-in decision: technicians capture battery-health readings, the app builds an evidence timeline and health range for the pack, managers record an appraisal, and sales share a buyer report with a QR link.",
    also: [
      "What does this app do?",
      "What does this web app do?",
      "What is this website?",
      "What is this?",
      "Explain this app",
      "What is this product for?",
    ],
  },
  {
    q: "Who is VoltVault for?",
    a: "EV dealerships. Service technicians record battery readings, managers review the evidence and set the appraisal, and sales staff share a buyer report. Buyers open that report from a QR code or link without needing an account.",
    also: ["Who uses this?", "Who is this for?", "Who should use this app?"],
  },
  {
    q: "How do I get started? How do I use this?",
    a: "Sign in with one of the demo roles. As a technician, open a vehicle and choose Add reading to record battery health (type it or upload a photo of the diagnostic screen). As a manager, open a vehicle to see its health range, forecast and appraisal. From there you can publish a buyer report.",
    also: ["How do I use this app?", "Where do I start?", "How does it work?"],
  },
  {
    q: "What can each role do? manager technician sales permissions",
    a: "Technicians capture and confirm readings (manual, photo OCR, VIN scan). Managers see everything, including the illustrative appraisal, pricing policy and decisions. Sales see vehicle health and share reports, but not internal offer data, notes or full VINs.",
  },
  {
    q: "How do I add or record a new battery health reading?",
    a: "Open the vehicle (Dashboard capture queue or Vehicles), choose Add reading, then enter the value manually or upload a photo of the diagnostic screen. Review what was read and confirm it. Only confirmed health readings affect the assessment.",
  },
  {
    q: "How does photo OCR work? Read in browser, Read with AI, scan a screen",
    a: "On the capture screen, upload a photo of the diagnostic screen. 'Read in browser' runs Tesseract.js on your device; 'Read with AI' sends the image to the configured open vision model (for example Qwen3-VL). Either way the text goes through safety rules and a person must confirm the value.",
  },
  {
    q: "Why was my photo reading marked ambiguous? charge level state of charge SOC",
    a: "A charge level (state of charge, how full the battery is right now) is not battery health (how much capacity the pack has left). If a screen only shows charge, or the wording is unclear, the reading is held as ambiguous so it can't silently become a health value. Enter it manually if you know the health figure.",
    also: [
      "Why is my reading ambiguous?",
      "Why was my photo rejected?",
      "Why didn't it accept my photo reading?",
      "What's the difference between charge and health?",
    ],
  },
  {
    q: "What does the health range and evidence quality mean?",
    a: "The health range comes from confirmed readings only. Same-day readings count once, sources have different error allowances, and readings that disagree or jump without explanation widen the range and raise a warning for review.",
  },
  {
    q: "What is the Bayesian forecast? fleet prior degradation prediction health model",
    a: "The forecast starts from VoltVault's health model, trained on real used EVs with independent battery tests, which gives each car an expected health line from its age, mileage and pack size. Each confirmed reading updates that line toward the pack's own history. Dashboard (BMS) readings are corrected for the bias and noise the model learned from real cars. For a replaced pack or unknown mileage, the forecast falls back to the Geotab fleet average (about 2.3% a year). Ranges are 80% ranges. It is a statistical estimate, not an OEM determination.",
  },
  {
    q: "How long will the battery last? remaining usable life 80% 70%",
    a: "Remaining life projects when the pack drops below 80% (retail confidence) and 70% (warranty floor reference), with a mileage range from observed annual driving. The times come from the Bayesian forecast, which weighs this pack's readings against what its age and mileage predict. The pack's own slope appears only as an observed trend once its readings span at least 2 years with no conflicts. Without a current reading it says 'insufficient evidence' instead of guessing.",
  },
  {
    q: "Is the battery still under warranty? transferable coverage",
    a: "Battery warranty rules are encoded for US 2023 Ford Mustang Mach-E and Chevrolet Bolt EV/EUV. Other vehicles show 'needs verification'. Even for covered models, confirm market, sale state, ownership and transfer eligibility; the app does not make warranty decisions.",
  },
  {
    q: "How do I verify or scan the VIN barcode?",
    a: "On the capture screen, use Verify the VIN: scan the barcode on the door jamb or windshield with the camera, or from a photo. It uses the open-source ZXing reader, compares the result to this vehicle and checks the North American check digit.",
  },
  {
    q: "How do I fix or correct a wrong reading? exclude supersede",
    a: "Open the reading and choose 'Correct this reading' to supersede it with the right value, or exclude it from the assessment with a reason. The original stays in the audit history.",
  },
  {
    q: "How is the appraisal or trade-in offer calculated? battery adjustment price",
    a: "The battery adjustment compares this pack with a typical car of the same age and mileage over the next 3 years. It has two parts: the capacity lost, down to 70%, times the value of one point of health; and the chance of falling below 70% without warranty cover, times the cost of a new pack. One point is worth 1% of the pack's cost (nominal kWh times the dealer's $/kWh), or the dealer's calibrated rate once its own EV sales support one. The dealer policy caps the adjustment. A manager records the final decision, with a reason when review is needed.",
  },
  {
    q: "How do I share a buyer report? QR code PDF link",
    a: "From the vehicle, create a report, then open its preview and choose Publish report. Buyers get an immutable snapshot with a QR code, link and PDF. Reports can expire or be revoked, and they exclude internal pricing, notes, technician identities and attachments. New readings do not rewrite a published version.",
  },
  {
    q: "Can I talk to it? voice input microphone dictate notes",
    a: "Yes. Press the microphone in this chat or next to capture notes. Speech is transcribed on your device by the open-source Whisper tiny model; audio is not uploaded.",
  },
  {
    q: "What is the circularity planner? sustainability second life recycling carbon CO2 measure next",
    a: "The Circularity page routes every pack to its best next life (retail, retail with disclosure, or a second-life route) with a probability for each, using the Bayesian forecast over the next 3 years. It ranks which batteries are worth measuring next by how much one reading would firm up the decision, forecasts how much capacity will reach the 70% second-life window each year, and sizes the manufacturing CO2e embodied in packs kept in use (IVL 2019: 61-106 kg CO2e/kWh). It recommends; people decide.",
  },
  {
    q: "Which AI models does VoltVault use? privacy open source",
    a: "Open-source models: Tesseract.js (OCR), ZXing (VIN barcodes), Whisper tiny (voice) and MiniLM (help search) run in your browser. When configured, an open model such as Qwen via Ollama reads photos and answers chat. AI never sets a number by itself: people confirm readings, and chat only explains figures the app already computed.",
  },
  {
    q: "How does VoltVault connect to Tekion? DMS integration export APC outbox",
    a: "Today it works with Tekion DMS exports: import an inventory or closed-deals CSV, and new VINs become vehicles with an open inspection. Battery appraisals go to an outbox as a versioned JSON payload ready to attach to the deal. Sending them straight to Tekion's Automotive Partner Cloud (APC) needs partner approval and credentials, which this demo does not have. VoltVault is not affiliated with or endorsed by Tekion.",
    also: ["Is this connected to Tekion?", "Does it work with my DMS?"],
  },
  {
    q: "Which battery should we test next? measure next queue value of a reading",
    a: "The 'Test these next' list on the dashboard and the Circularity page ranks packs by how much one new diagnostic reading would firm up the route decision (retail, retail with disclosure or second life), shown as '+N pts' of confidence, with the chance the route changes. Packs whose route is already settled are left out.",
    also: ["What should I test next?", "Which car needs a reading?"],
  },
  {
    q: "Is my data private? privacy VIN pricing buyer report",
    a: "Sales staff never see internal pricing, override reasons or attachments. Buyer reports are fixed snapshots of an allow-listed set of fields with a masked VIN, and they can expire or be revoked. Public pages return no internal IDs, prices or full VINs. OCR, VIN scanning, voice and help search run in your browser; photos and chat go to an AI model only when the dealer has configured one.",
    also: ["Who can see my data?", "Is the VIN shared?"],
  },
];

/** Every phrasing to embed, with the entry it belongs to. */
export const HELP_PHRASES = HELP.flatMap((e, i) => [
  { i, text: e.q + " " + e.a },
  { i, text: e.q },
  ...(e.also ?? []).map((text) => ({ i, text })),
]);

const GREETING =
  /^(hi+|hey+|hello+|hii+|yo|hola|namaste|sup|good (morning|afternoon|evening)|help|help me|what can you do\??|who are you\??)[\s!.?]*$/i;
const THANKS = /^(thanks?|thank you|thx|ty|ok(ay)?|cool|great|nice)[\s!.]*$/i;

/** Instant replies for small talk, which the help search can't match. */
export function smallTalk(text: string): string | null {
  const t = text.trim();
  if (GREETING.test(t))
    return "Hi! I'm the VoltVault assistant. VoltVault helps EV dealerships check a used battery's health and turn that into a fair trade-in decision. Ask me how readings, the battery forecast, warranty or buyer reports work, or tap a suggestion below.";
  if (THANKS.test(t))
    return "You're welcome! Anything else you'd like to know?";
  return null;
}

/** Plain word-overlap fallback for when the embedding model can't load (offline). */
export function keywordRank(query: string) {
  const words = new Set(query.toLowerCase().match(/[a-z0-9%]{3,}/g) ?? []);
  return HELP.map((e, i) => {
    const text = [e.q, e.a, ...(e.also ?? [])].join(" ").toLowerCase();
    let score = 0;
    words.forEach((w) => text.includes(w) && score++);
    return { i, score: words.size ? score / words.size : 0 };
  }).sort((a, b) => b.score - a.score);
}
