// Live updates over WebSocket. Every message is re-dispatched as a window "ciron:live" event:
//   window.addEventListener("ciron:live", (e) => e.detail.type === "sale" && reload())
import { api, loadSession } from "./api";

let socket = null;
let retry = 0;
let timer = null;
let stopped = true;

function url(token) {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/ws/live/?token=${encodeURIComponent(token)}`;
}

function emit(detail) {
  window.dispatchEvent(new CustomEvent("ciron:live", { detail }));
}

function schedule() {
  if (stopped) return;
  clearTimeout(timer);
  const delay = Math.min(30000, 1000 * 2 ** retry) + Math.random() * 500;
  retry += 1;
  timer = setTimeout(connect, delay);
}

function connect() {
  const s = loadSession();
  if (stopped || !s?.access) return;
  try {
    socket = new WebSocket(url(s.access));
  } catch {
    schedule();
    return;
  }
  socket.onopen = () => { retry = 0; emit({ type: "connected" }); };
  socket.onmessage = (m) => { try { emit(JSON.parse(m.data)); } catch { /* ignore junk */ } };
  socket.onclose = async (e) => {
    emit({ type: "disconnected" });
    if (e.code === 4401) {
      // access token expired: any API call refreshes it, then reconnect
      try { await api("/auth/me/"); } catch { /* signed out or offline */ }
    }
    schedule();
  };
}

export function startLive() {
  if (!stopped) return;
  stopped = false;
  retry = 0;
  connect();
}

export function stopLive() {
  stopped = true;
  clearTimeout(timer);
  if (socket) { socket.onclose = null; socket.close(); socket = null; }
}
