"use strict";

const SHELL_CACHE = "btc-desk-v4-shell-v1";
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./salam.html",
  "./privacy.html",
  "./style.css",
  "./app.js",
  "./traps.js",
  "./sr_map.js",
  "./prompts.js",
  "./lang.js",
  "./manifest.json",
  "./assets/btc-desktop-v4-icon.png",
  "./assets/icons/icon-192.png",
  "./assets/icons/icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  // Fail-closed: NEVER serve cached live telemetry JSON/MD or third-party ticker/API responses.
  if (
    url.origin !== self.location.origin ||
    url.pathname.includes("/data/") ||
    url.pathname.endsWith(".json") ||
    url.pathname.endsWith(".md")
  ) {
    return;
  }

  // Stale-While-Revalidate for local HTML/CSS/JS/icon shell assets.
  event.respondWith(
    caches.open(SHELL_CACHE).then(async (cache) => {
      const cached = await cache.match(req, { ignoreSearch: false });
      const netPromise = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === "basic") {
            cache.put(req, res.clone());
          }
          return res;
        })
        .catch(() => cached);
      return cached || netPromise;
    })
  );
});
