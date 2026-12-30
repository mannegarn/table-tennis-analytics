// Lazy loading with IntersectionObserver.
//
// Images: an <img> starts with a small local src (a placeholder, or nothing)
// and keeps the real URL in data-src. One shared observer swaps in the real
// URL when the image comes within IMAGE_MARGIN of the screen, so photos far
// down the list are never downloaded unless you scroll towards them.
// The margin is under one screen: photos are the largest download by far
// (about 155 kB each), so few are fetched that nobody scrolls to. Once downloaded, public/sw.js keeps a copy.
//
// Lists: renderInChunks() draws the first chunk of rows, then watches an
// empty "sentinel" element under the list. When it comes near the screen,
// the next chunk is added, so a list has no end you have to ask for.

const IMAGE_MARGIN = "600px 0px";
const LIST_MARGIN = "1500px 0px";

let imageObserver: IntersectionObserver | null = null;
const errorHandlers = new WeakMap<HTMLImageElement, () => void>();

function loadImage(img: HTMLImageElement): void {
  const src = img.dataset.src;
  if (!src) return;
  const srcset = img.dataset.srcset;
  delete img.dataset.src;
  delete img.dataset.srcset;

  img.addEventListener("load", () => img.classList.add("is-loaded"), { once: true });
  img.addEventListener(
    "error",
    () => {
      img.removeAttribute("srcset");
      errorHandlers.get(img)?.();
    },
    { once: true },
  );
  if (srcset) img.srcset = srcset;
  img.src = src;
}

function getImageObserver(): IntersectionObserver | null {
  if (!("IntersectionObserver" in window)) return null;
  imageObserver ??= new IntersectionObserver(
    (entries, observer) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        observer.unobserve(entry.target);
        loadImage(entry.target as HTMLImageElement);
      }
    },
    { rootMargin: IMAGE_MARGIN },
  );
  return imageObserver;
}

/**
 * Load an image's data-src (and data-srcset) when it nears the screen.
 * onError runs if the real image fails, e.g. to show a placeholder.
 */
export function lazyImage(img: HTMLImageElement, onError?: () => void): void {
  if (onError) errorHandlers.set(img, onError);
  const observer = getImageObserver();
  if (observer) observer.observe(img);
  else loadImage(img); // Very old browser: load straight away.
}

/** Stop watching images inside root, e.g. before the list is redrawn. */
export function forgetImagesIn(root: ParentNode): void {
  if (!imageObserver) return;
  for (const img of root.querySelectorAll<HTMLImageElement>("img[data-src]")) {
    imageObserver.unobserve(img);
  }
}

interface ChunkOptions<T> {
  list: HTMLElement;
  items: readonly T[];
  chunkSize: number;
  /** Rows to draw at once, if more than a chunk. */
  firstChunk?: number;
  /** Scrolling container to watch (defaults to the viewport). */
  root?: Element | null;
  /** Element to place the sentinel after (defaults to list; pass the table when list is a tbody). */
  after?: HTMLElement;
  /** How early to load the next chunk. */
  rootMargin?: string;
  renderItem: (item: T, index: number) => HTMLElement;
}

/**
 * Draw items into list chunkSize at a time, adding more as you scroll.
 * Returns a function that stops the scrolling watcher.
 */
export function renderInChunks<T>({
  list,
  items,
  chunkSize,
  firstChunk = 0,
  root = null,
  after = list,
  rootMargin = LIST_MARGIN,
  renderItem,
}: ChunkOptions<T>): () => void {
  let shown = 0;

  const appendChunk = (size = chunkSize): void => {
    const fragment = document.createDocumentFragment();
    const end = Math.min(shown + size, items.length);
    for (let i = shown; i < end; i++) {
      const item = items[i];
      if (item !== undefined) fragment.append(renderItem(item, i));
    }
    shown = end;
    list.append(fragment);
  };

  appendChunk(Math.max(chunkSize, firstChunk));
  if (shown >= items.length || !("IntersectionObserver" in window)) {
    return () => {};
  }

  const sentinel = document.createElement("div");
  sentinel.className = "scroll-sentinel";
  sentinel.setAttribute("aria-hidden", "true");
  after.after(sentinel);

  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      appendChunk();
      if (shown >= items.length) {
        stop();
        return;
      }
      // Re-observe so the check runs again: on a tall screen the sentinel
      // can still be visible after a chunk, and no new event would fire.
      observer.unobserve(sentinel);
      observer.observe(sentinel);
    },
    { root, rootMargin },
  );
  observer.observe(sentinel);

  function stop(): void {
    observer.disconnect();
    sentinel.remove();
  }
  return stop;
}
