// Open-source models that run in the browser through transformers.js (ONNX Runtime Web).
// Each loads on first use and is cached by the browser, so nothing needs a server or key.
//   all-MiniLM-L6-v2 (sentence-transformers, Apache-2.0): ~23 MB, semantic help search
//   whisper-tiny.en (OpenAI Whisper, MIT): ~40 MB, speech to text for hands-busy staff

export const EMBED_MODEL = "Xenova/all-MiniLM-L6-v2";
export const SPEECH_MODEL = "onnx-community/whisper-tiny.en";

type Progress = (percent: number) => void;

const cache = new Map<string, Promise<any>>();

function load(task: string, model: string, onProgress?: Progress) {
  if (!cache.has(model)) {
    const p = import("@huggingface/transformers").then(({ pipeline }) =>
      pipeline(task as any, model, {
        dtype: "q8",
        progress_callback: (info: any) => {
          if (info.status === "progress_total" || info.status === "progress")
            onProgress?.(Math.round(info.progress ?? 0));
        },
      }),
    );
    // A failed download can be retried on the next call.
    p.catch(() => cache.delete(model));
    cache.set(model, p);
  }
  return cache.get(model)!;
}

export function warmEmbedder(onProgress?: Progress) {
  return load("feature-extraction", EMBED_MODEL, onProgress);
}

/** Unit-length sentence embeddings, one row per text. */
export async function embed(texts: string[]): Promise<number[][]> {
  const extractor = await warmEmbedder();
  const out = await extractor(texts, { pooling: "mean", normalize: true });
  return out.tolist();
}

export const dot = (a: number[], b: number[]) =>
  a.reduce((sum, x, i) => sum + x * b[i], 0);

/** Records from the microphone until stop() is called; resolves with 16 kHz mono samples. */
export async function recordAudio() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const recorder = new MediaRecorder(stream);
  const chunks: Blob[] = [];
  recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  const done = new Promise<Float32Array>((resolve, reject) => {
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      try {
        const buffer = await new Blob(chunks).arrayBuffer();
        const ctx = new AudioContext({ sampleRate: 16000 });
        const audio = await ctx.decodeAudioData(buffer);
        await ctx.close();
        resolve(audio.getChannelData(0));
      } catch (e) {
        reject(e);
      }
    };
  });
  recorder.start();
  return { stop: () => recorder.stop(), done };
}

export async function transcribe(
  samples: Float32Array,
  onProgress?: Progress,
): Promise<string> {
  const asr = await load(
    "automatic-speech-recognition",
    SPEECH_MODEL,
    onProgress,
  );
  const out = await asr(samples);
  return String(out.text ?? "").trim();
}
