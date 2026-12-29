// The way in to this page: the table rolls in over the page the visitor came from, as on the way out
// (leave.ts) but backwards. Then that page fades into this one.
//
// The browser does that part (a view transition), with the styles in rally.css. It takes its picture of
// this page when the page first shows, so the table has to be drawn by then: rally.html makes the page
// wait for the code, and marks a change of page for which that worked with the type "table-in".

type Reveal = Event & { viewTransition?: (ViewTransition & { types?: Set<string> }) | null };

/** Call this once the browser starts to change pages, and say if the table rolls over the last page. */
export function changeOfPage(starts: (rollsOver: boolean) => void): void {
  const root = document.documentElement;
  // This browser says nothing about it, or it is already over.
  if (!("onpagereveal" in window) || root.dataset.revealed !== undefined) {
    starts(false);
    return;
  }
  addEventListener(
    "pagereveal",
    ({ viewTransition: change }: Reveal) => {
      if (!change?.types?.has("table-in")) starts(false);
      // Not ready: the browser skipped it, in a hidden tab for example.
      else change.ready.then(() => starts(true)).catch(() => starts(false));
    },
    { once: true },
  );
}
