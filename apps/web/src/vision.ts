// In-browser computer vision. Libraries load on first use to keep the main bundle small,
// and nothing here needs a server, so it works on any deployment.

export type PreparedImage = {
  blob: Blob;
  url: string;
  sharpness: number;
  sharp: boolean;
};

const MAX_SIDE = 1600;
const METRIC_SIDE = 800;
// Variance of the Laplacian on an 800px grayscale image. Below ~100 text edges are smeared.
const BLUR_THRESHOLD = 100;

function draw(source: ImageBitmap, maxSide: number) {
  const scale = Math.min(1, maxSide / Math.max(source.width, source.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(source.width * scale));
  canvas.height = Math.max(1, Math.round(source.height * scale));
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return { canvas, ctx };
}

function laplacianVariance(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
) {
  const px = ctx.getImageData(0, 0, w, h).data;
  const gray = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++)
    gray[i] = 0.299 * px[i * 4] + 0.587 * px[i * 4 + 1] + 0.114 * px[i * 4 + 2];
  let sum = 0;
  let sumSq = 0;
  let n = 0;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const lap =
        4 * gray[i] - gray[i - 1] - gray[i + 1] - gray[i - w] - gray[i + w];
      sum += lap;
      sumSq += lap * lap;
      n++;
    }
  }
  if (!n) return 0;
  const mean = sum / n;
  return sumSq / n - mean * mean;
}

export async function prepareImage(file: Blob): Promise<PreparedImage> {
  const bitmap = await createImageBitmap(file);
  const metric = draw(bitmap, METRIC_SIDE);
  const sharpness = laplacianVariance(
    metric.ctx,
    metric.canvas.width,
    metric.canvas.height,
  );
  const { canvas } = draw(bitmap, MAX_SIDE);
  bitmap.close();
  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error("Could not encode the image"))),
      "image/jpeg",
      0.9,
    ),
  );
  return {
    blob,
    url: URL.createObjectURL(blob),
    sharpness: Math.round(sharpness),
    sharp: sharpness >= BLUR_THRESHOLD,
  };
}

export async function readInBrowser(
  image: Blob,
  onProgress?: (fraction: number) => void,
): Promise<{ text: string; confidence: number }> {
  const { createWorker } = await import("tesseract.js");
  // VITE_OCR_BASE: a folder with the reader's files, so photos can be read without internet.
  const base = import.meta.env.VITE_OCR_BASE;
  const worker = await createWorker("eng", undefined, {
    ...(base && {
      workerPath: `${location.origin}${base}/worker.min.js`,
      corePath: `${location.origin}${base}`,
      langPath: `${location.origin}${base}`,
    }),
    logger: (m: { status: string; progress: number }) => {
      if (m.status === "recognizing text") onProgress?.(m.progress);
    },
  });
  try {
    const { data } = await worker.recognize(image);
    return {
      text: data.text,
      confidence: Math.max(0, Math.min(1, data.confidence / 100)),
    };
  } finally {
    await worker.terminate();
  }
}

// VIN alphabet excludes I, O and Q.
const VIN_RUN = /[A-HJ-NPR-Z0-9]{17}/;

export function extractVin(raw: string): string | null {
  let s = raw.toUpperCase().replace(/[^A-Z0-9]/g, "");
  // US door-jamb Code 39 labels often prefix an "I" import marker.
  if (s.length === 18 && s.startsWith("I")) s = s.slice(1);
  const run = s.match(VIN_RUN);
  if (run) return run[0];
  return s.length === 17 ? s : null;
}

const VALUES: Record<string, number> = {
  A: 1,
  B: 2,
  C: 3,
  D: 4,
  E: 5,
  F: 6,
  G: 7,
  H: 8,
  J: 1,
  K: 2,
  L: 3,
  M: 4,
  N: 5,
  P: 7,
  R: 9,
  S: 2,
  T: 3,
  U: 4,
  V: 5,
  W: 6,
  X: 7,
  Y: 8,
  Z: 9,
};
const WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2];

// North American check digit (position 9). Other markets may not use one.
export function vinCheckDigit(vin: string): "valid" | "invalid" | "not_a_vin" {
  if (!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin)) return "not_a_vin";
  let sum = 0;
  for (let i = 0; i < 17; i++) {
    const c = vin[i];
    sum += (/\d/.test(c) ? Number(c) : VALUES[c]) * WEIGHTS[i];
  }
  const r = sum % 11;
  return (r === 10 ? "X" : String(r)) === vin[8] ? "valid" : "invalid";
}

async function barcodeReader() {
  const [{ BrowserMultiFormatReader }, { BarcodeFormat, DecodeHintType }] =
    await Promise.all([import("@zxing/browser"), import("@zxing/library")]);
  const hints = new Map();
  hints.set(DecodeHintType.POSSIBLE_FORMATS, [
    BarcodeFormat.CODE_39,
    BarcodeFormat.CODE_128,
    BarcodeFormat.DATA_MATRIX,
    BarcodeFormat.QR_CODE,
    BarcodeFormat.PDF_417,
  ]);
  hints.set(DecodeHintType.TRY_HARDER, true);
  return new BrowserMultiFormatReader(hints);
}

export async function scanVinFromImage(url: string): Promise<string | null> {
  const reader = await barcodeReader();
  try {
    return extractVin((await reader.decodeFromImageUrl(url)).getText());
  } catch {
    return null;
  }
}

export async function scanVinFromCamera(
  video: HTMLVideoElement,
  onVin: (vin: string) => void,
): Promise<{ stop: () => void }> {
  const reader = await barcodeReader();
  return reader.decodeFromVideoDevice(
    undefined,
    video,
    (result, _error, controls) => {
      const vin = result ? extractVin(result.getText()) : null;
      if (vin) {
        controls.stop();
        onVin(vin);
      }
    },
  );
}
