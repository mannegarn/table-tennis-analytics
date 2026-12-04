/**
 * Start the image cache in public/sw.js, which keeps a copy of every player
 * photo and flag after its first download. Browsers only allow this on
 * https or localhost; elsewhere the page works the same, just without it.
 */
export function registerImageCache(): void {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker
    .register(`${import.meta.env.BASE_URL}sw.js`)
    .catch((error: unknown) => console.warn("Image cache not started:", error));
}
