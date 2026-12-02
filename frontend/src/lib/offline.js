// Offline till: the catalogue and a queue of unsent sales live in IndexedDB on this device.
// Sales rung up offline carry a client_id, so re-sending one after a dropped connection can never
// record it twice (the server returns the existing sale).
import { api, isNetworkError, loadSession } from "./api";

const DB = "ciron-offline";
const VERSION = 1;

function open() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv");
      if (!db.objectStoreNames.contains("queue")) db.createObjectStore("queue", { keyPath: "client_id" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function tx(store, mode, fn) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const t = db.transaction(store, mode);
    const result = fn(t.objectStore(store));
    t.oncomplete = () => resolve(result instanceof IDBRequest ? result.result : result);
    t.onerror = () => reject(t.error);
  });
}

const scope = () => {
  const s = loadSession();
  return `${s?.business?.id || "x"}:${s?.branchId || "main"}`;
};

export const newClientId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);

// ---- catalogue -------------------------------------------------------------------------------------------
export async function refreshCatalog() {
  const data = await api("/products/offline_catalog/");
  await tx("kv", "readwrite", (s) => s.put({ ...data, saved_at: Date.now() }, `catalog:${scope()}`));
  return data;
}

export async function getCatalog() {
  try {
    const req = await tx("kv", "readonly", (s) => s.get(`catalog:${scope()}`));
    return req || null;
  } catch {
    return null;
  }
}

export function searchCatalog(catalog, q) {
  const term = q.trim().toLowerCase();
  if (!catalog || !term) return { exact: false, results: [] };
  const exact = catalog.products.filter((p) => p.barcode === q.trim() || p.sku?.toLowerCase() === term
    || p.units.some((u) => u.barcode && u.barcode === q.trim()));
  if (exact.length) {
    return { exact: true, results: exact.map((p) => ({ ...p, scanned_unit: p.units.find((u) => u.barcode === q.trim())?.id || null })) };
  }
  const words = term.split(/\s+/);
  return { exact: false, results: catalog.products.filter((p) => words.every((w) => p.name.toLowerCase().includes(w) || p.sku?.toLowerCase().includes(w))).slice(0, 20) };
}

// ---- queue of sales waiting to reach the server ------------------------------------------------------------
export async function queueSale(entry) {
  await tx("queue", "readwrite", (s) => s.put({ ...entry, scope: scope(), status: "waiting", error: "", queued_at: Date.now() }));
  window.dispatchEvent(new CustomEvent("ciron:queue"));
}

export async function listQueue() {
  try {
    const all = await tx("queue", "readonly", (s) => s.getAll());
    return (all || []).filter((e) => e.scope === scope()).sort((a, b) => a.queued_at - b.queued_at);
  } catch {
    return [];
  }
}

async function removeQueued(id) {
  await tx("queue", "readwrite", (s) => s.delete(id));
}

async function updateQueued(entry) {
  await tx("queue", "readwrite", (s) => s.put(entry));
}

export async function discardQueued(id) {
  await removeQueued(id);
  window.dispatchEvent(new CustomEvent("ciron:queue"));
}

let syncing = null;
/** Send every waiting sale. Stops at the first network failure; a sale the server refuses is kept and
 *  marked so a manager can look at it, and the rest continue. */
export function syncQueue() {
  if (syncing) return syncing;
  syncing = (async () => {
    let sent = 0;
    for (const entry of await listQueue()) {
      try {
        await api("/sales/checkout/", { method: "POST", body: { ...entry.payload, client_id: entry.client_id, offline_at: new Date(entry.created_at).toISOString() } });
        await removeQueued(entry.client_id);
        sent += 1;
      } catch (err) {
        if (isNetworkError(err)) break;
        await updateQueued({ ...entry, status: "rejected", error: err.message });
      }
    }
    window.dispatchEvent(new CustomEvent("ciron:queue"));
    return sent;
  })().finally(() => { syncing = null; });
  return syncing;
}
