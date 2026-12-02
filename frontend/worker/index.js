// Same-origin proxy: the browser only ever talks to <shop>.ciron.co.ke, so no CORS is needed and the
// WebSocket at /ws/live/ keeps working. The shop is identified by the X-Business header the app sends.
const BACKEND = ["/api/", "/ws/", "/media/", "/admin/", "/static/"];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!BACKEND.some((p) => url.pathname.startsWith(p))) return env.ASSETS.fetch(request);

    if (!env.API_ORIGIN) {
      return Response.json({ detail: "The Ciron server is not connected yet (API_ORIGIN is not set)." }, { status: 503 });
    }
    const target = new URL(url.pathname + url.search, env.API_ORIGIN);
    const headers = new Headers(request.headers);
    headers.set("X-Forwarded-Proto", "https");
    headers.set("X-Forwarded-Host", url.host);
    // Subrequests to the same zone go to the origin server, not back through this Worker.
    return fetch(new Request(target, { method: request.method, headers, body: request.body, redirect: "manual" }));
  },
};
