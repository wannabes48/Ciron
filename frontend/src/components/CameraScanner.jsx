import { useEffect, useRef, useState } from "react";
import { Camera, X } from "lucide-react";

/**
 * Scan barcodes with the phone or laptop camera (ZXing). Loaded on demand so the till stays fast.
 * continuous: keep scanning after each hit (POS); otherwise close after the first code.
 * Cameras only work on https:// or localhost.
 */
export default function CameraScanner({ open, onClose, onDetected, continuous = false }) {
  const video = useRef(null);
  const controls = useRef(null);
  const last = useRef({ code: "", at: 0 });
  const [error, setError] = useState("");
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState(() => {
    try { return localStorage.getItem("ciron.camera") || ""; } catch { return ""; }
  });
  const [hit, setHit] = useState("");

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setError("");
    (async () => {
      try {
        const { BrowserMultiFormatReader } = await import("@zxing/browser");
        const cams = await BrowserMultiFormatReader.listVideoInputDevices();
        if (cancelled) return;
        setDevices(cams);
        const back = cams.find((c) => /back|rear|environment/i.test(c.label));
        const chosen = cams.find((c) => c.deviceId === deviceId) ? deviceId : (back || cams[cams.length - 1])?.deviceId;
        const reader = new BrowserMultiFormatReader();
        controls.current = await reader.decodeFromVideoDevice(chosen || undefined, video.current, (result) => {
          if (!result) return;
          const code = result.getText();
          const now = Date.now();
          if (code === last.current.code && now - last.current.at < 2000) return; // same item still in view
          last.current = { code, at: now };
          beep();
          setHit(code);
          onDetected(code);
          if (!continuous) close();
        });
      } catch (e) {
        if (!cancelled) {
          setError(e?.name === "NotAllowedError" ? "Camera permission was refused. Allow the camera for this site in the browser settings."
            : !window.isSecureContext ? "The camera only works when Ciron is opened over https."
              : "No camera found on this device.");
        }
      }
    })();
    return () => { cancelled = true; controls.current?.stop(); controls.current = null; };
  }, [open, deviceId]); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => { controls.current?.stop(); controls.current = null; onClose(); };
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/80 p-4" role="dialog" aria-label="Scan barcode with camera">
      <div className="w-full max-w-md overflow-hidden rounded-2xl bg-slate-900 text-white">
        <div className="flex items-center gap-2 p-3">
          <Camera className="h-5 w-5" /><span className="font-medium">Point the camera at a barcode</span>
          <button onClick={close} className="ml-auto grid h-11 w-11 place-items-center rounded-lg hover:bg-white/10" aria-label="Close camera"><X className="h-5 w-5" /></button>
        </div>
        <div className="relative aspect-[4/3] bg-black">
          <video ref={video} className="h-full w-full object-cover" muted playsInline />
          <div className="pointer-events-none absolute inset-x-8 top-1/2 h-24 -translate-y-1/2 rounded-lg border-2 border-white/70" />
          {error && <div className="absolute inset-0 grid place-items-center p-6 text-center text-sm">{error}</div>}
        </div>
        <div className="flex items-center gap-2 p-3 text-sm">
          {hit ? <span>Added <span className="font-mono">{hit}</span>{continuous ? ". Scan the next item." : ""}</span> : <span className="text-slate-300">Hold steady, about 15 cm away.</span>}
          {devices.length > 1 && (
            <select value={deviceId} onChange={(e) => { setDeviceId(e.target.value); try { localStorage.setItem("ciron.camera", e.target.value); } catch { /* ignore */ } }}
              className="ml-auto h-9 rounded-md bg-slate-800 px-2 text-xs" aria-label="Camera">
              {devices.map((d, i) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>)}
            </select>
          )}
        </div>
      </div>
    </div>
  );
}

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 1400;
    g.gain.value = 0.08;
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.08);
  } catch { /* no audio */ }
}
