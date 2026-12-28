// Image cache for player photos and flags (a service worker).
//
// Plain JavaScript in public/, because the browser loads it as its own file.
// src/lib/image-cache.ts registers it.
//
// The first time a photo or flag is shown it is downloaded as usual and a
// copy is kept in the browser's Cache Storage. After that it comes from the
// copy, with no network request, even on later visits. Only images from the
// hosts below are touched; every other request goes through as normal.
//
// To throw away all kept copies (e.g. after the photos change), change
// CACHE_NAME. The old cache is deleted when the new worker starts.

const CACHE_NAME = "pps-images-v1";
const IMAGE_HOSTS = new Set(["wttsimfiles.blob.core.windows.net", "www.ttbl.de", "flagcdn.com"]);

self.addEventListener("install", () => {
  // Start straight away instead of waiting for old tabs to close.
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name.startsWith("pps-images-") && name !== CACHE_NAME) {
          await caches.delete(name);
        }
      }
      // Control pages that are already open, so their photos are cached too.
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.destination !== "image") return;
  if (!IMAGE_HOSTS.has(new URL(request.url).hostname)) return;
  event.respondWith(cacheFirst(event));
});

async function cacheFirst(event) {
  const { request } = event;
  // Keeping copies can fail, for example when the storage is full. The picture must show anyway.
  const cache = await caches.open(CACHE_NAME).catch(() => null);
  const cached = await cache?.match(request.url).catch(() => undefined);
  if (cached) return cached;

  const response = await fetch(request);
  // Keep only good answers. An error kept here would stick for good.
  if (cache && response.ok) {
    event.waitUntil(cache.put(request.url, response.clone()).catch(() => undefined));
  }
  return response;
}
