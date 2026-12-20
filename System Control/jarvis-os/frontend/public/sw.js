/* Zypher Code AI Voice Assistant — Subpath-safe Service Worker */
const CACHE_VERSION = "zypher-code-pwa-v1";
const PRECACHE_ASSETS = [
  "./",
  "./index.html",
  "./offline.html",
  "./manifest.webmanifest",
  "./mascot.png",
  "./favicon-32x32.png",
  "./apple-touch-icon.png",
  "./icon-192.png",
  "./icon-512.png",
  "./icon-maskable-192.png",
  "./icon-maskable-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_VERSION)
      .then((cache) =>
        Promise.allSettled(
          PRECACHE_ASSETS.map((asset) => {
            const url = new URL(asset, self.registration.scope).href;
            return cache.add(url);
          })
        )
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key !== CACHE_VERSION)
            .map((oldKey) => caches.delete(oldKey))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  let reqUrl;
  try {
    reqUrl = new URL(request.url);
  } catch {
    return;
  }

  // Only handle same-origin HTTP(S) requests; bypass local backend API & WebSocket calls
  if (reqUrl.origin !== self.location.origin) {
    return;
  }
  if (reqUrl.pathname.includes("/api/") || reqUrl.pathname.includes("/ws")) {
    return;
  }

  // App navigations: network-first, fall back to cached shell or offline.html
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response && response.ok) {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(async () => {
          const cached = await caches.match(request);
          if (cached) return cached;
          const indexUrl = new URL("./index.html", self.registration.scope).href;
          const cachedIndex = await caches.match(indexUrl);
          if (cachedIndex) return cachedIndex;
          const offlineUrl = new URL("./offline.html", self.registration.scope).href;
          return (await caches.match(offlineUrl)) || Response.error();
        })
    );
    return;
  }

  // Static assets (JS, CSS, icons, images, manifest): stale-while-revalidate
  event.respondWith(
    caches.match(request).then((cached) => {
      const networkFetch = fetch(request)
        .then((response) => {
          if (response && response.status === 200 && response.type === "basic") {
            const copy = response.clone();
            caches.open(CACHE_VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => cached);
      return cached || networkFetch;
    })
  );
});
