// Keeps the app's own files on the phone so it opens while the laptop is unreachable.
// Never caches /api: habit data is handled (and shown as stale) by the app itself.
const CACHE = "momentum-shell-v1";

/** Fetch the page and the files it names; drop files an older build left behind. */
async function keep(response) {
  const cache = await caches.open(CACHE);
  const html = await response.clone().text();
  const assets = [...html.matchAll(/(?:src|href)="(\/[^"]+)"/g)].map((m) => m[1]);
  await cache.addAll(assets);
  await cache.put("/", response);
  const wanted = new Set(assets);
  for (const req of await cache.keys()) {
    const path = new URL(req.url).pathname;
    if (path.startsWith("/assets/") && !wanted.has(path)) await cache.delete(req);
  }
}

self.addEventListener("install", (e) => {
  e.waitUntil(fetch("/", { cache: "no-cache" }).then((r) => (r.ok ? keep(r) : Promise.reject(new Error("no page")))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/") || url.pathname === "/health") return;
  if (e.request.mode === "navigate") {
    // newest page when the laptop answers quickly, else the kept one
    e.respondWith(
      fetch(e.request, { signal: AbortSignal.timeout(3000) }).then(
        (r) => {
          if (!r.ok) return caches.match("/").then((hit) => hit || r);
          e.waitUntil(keep(r.clone()).catch(() => undefined));
          return r;
        },
        () => caches.match("/").then((hit) => hit || Response.error()),
      ),
    );
    return;
  }
  e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request)));
});
