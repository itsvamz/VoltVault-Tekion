import { useEffect, useRef, useState } from "react";
import { Camera, ImageUp, ScanLine, X } from "lucide-react";
import { scanVinFromCamera, scanVinFromImage, vinCheckDigit } from "./vision";

const CHECK_TEXT = {
  valid: "Check digit valid",
  invalid: "Check digit fails: rescan or compare by eye",
  not_a_vin: "Not a standard 17-character VIN format",
};

export function VinCheck({ expected }: { expected: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const controls = useRef<{ stop: () => void } | null>(null);
  const [scanning, setScanning] = useState(false);
  const [message, setMessage] = useState("");
  const [vin, setVin] = useState<string | null>(null);

  useEffect(() => () => controls.current?.stop(), []);

  function found(value: string) {
    controls.current = null;
    setScanning(false);
    setVin(value);
    setMessage("");
  }

  async function startCamera() {
    setVin(null);
    setMessage(
      "Point the camera at the VIN barcode on the door jamb or windshield.",
    );
    setScanning(true);
    try {
      // Wait a frame so the <video> element is mounted.
      await new Promise((r) => requestAnimationFrame(r));
      controls.current = await scanVinFromCamera(video.current!, found);
    } catch (e) {
      setScanning(false);
      const name = (e as Error).name;
      setMessage(
        name === "NotAllowedError"
          ? "Camera permission was denied. Allow camera access or scan from a photo."
          : "No camera is available here. Scan from a photo instead.",
      );
    }
  }

  function stopCamera() {
    controls.current?.stop();
    controls.current = null;
    setScanning(false);
    setMessage("");
  }

  async function fromPhoto(file: File) {
    setVin(null);
    setMessage("Reading the barcode…");
    const url = URL.createObjectURL(file);
    try {
      const value = await scanVinFromImage(url);
      if (value) found(value);
      else
        setMessage(
          "No VIN barcode found. Try a straighter, closer photo of the label.",
        );
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  const match = vin !== null && vin === expected.toUpperCase();
  const check = vin ? vinCheckDigit(vin) : null;

  return (
    <section className="card vin-check" aria-labelledby="vin-check-title">
      <div className="vin-check-head">
        <ScanLine size={20} />
        <h2 id="vin-check-title">Verify the VIN</h2>
        <span className="badge teal">ZXing barcode scan</span>
      </div>
      <p className="muted">
        Scan the VIN barcode so this reading is recorded against the right car.
      </p>
      <div className="vin-actions">
        {scanning ? (
          <button type="button" onClick={stopCamera}>
            <X size={16} /> Stop camera
          </button>
        ) : (
          <button type="button" onClick={startCamera}>
            <Camera size={16} /> Scan with camera
          </button>
        )}
        <label className="button">
          <ImageUp size={16} /> Scan from photo
          <input
            type="file"
            accept="image/*"
            hidden
            aria-label="VIN barcode photo"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) fromPhoto(f);
            }}
          />
        </label>
      </div>
      {scanning && (
        <video ref={video} className="vin-video" muted playsInline />
      )}
      {message && <p role="status">{message}</p>}
      {vin && (
        <div className={"vin-result " + (match ? "ok" : "bad")} role="status">
          <code>{vin}</code>
          <strong>
            {match
              ? "Matches this vehicle"
              : `Does not match this vehicle (${expected})`}
          </strong>
          <small>{CHECK_TEXT[check!]}</small>
        </div>
      )}
    </section>
  );
}
