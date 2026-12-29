// Which pages there are, and how they are grouped in the top bar and the small tabs under it.
//
// The build reads this too (shell-html.ts), so it uses nothing from the browser.

export interface PageLink {
  /** The name of its file in html/, and "ratings" for index.html. */
  id: string;
  /** On its small tab, in the second row. */
  label: string;
  /** Shown there instead on phones, where all tabs of a group have to fit beside each other. */
  short?: string;
  /** The address, after the address of the site. */
  path: string;
  /** Both / Men / Women comes into the top bar with the data. Its room is kept, so nothing moves then. */
  lists?: true;
}

export interface Group {
  /** On the link in the top bar. It opens the first page. */
  label: string;
  /** Shown on the narrowest phones instead. */
  short?: string;
  /** With more than one, each has a small tab above the page. */
  pages: readonly PageLink[];
}

/** The links in the top bar, and the pages behind each. A new page is one line here. */
export const GROUPS: readonly Group[] = [
  {
    label: "Ratings",
    pages: [
      { id: "ratings", label: "Players", path: "", lists: true },
      { id: "countries", label: "Countries", path: "countries", lists: true },
      { id: "leagues", label: "Leagues", path: "leagues", lists: true },
    ],
  },
  { label: "Head to head", short: "H2H", pages: [{ id: "h2h", label: "Head to head", path: "h2h" }] },
  {
    label: "Records",
    pages: [
      { id: "records", label: "All time", path: "records", lists: true },
      { id: "years", label: "By year", short: "Years", path: "years", lists: true },
      { id: "recent", label: "Last 30 days", short: "30 days", path: "recent", lists: true },
      { id: "best", label: "Best against", short: "Best vs", path: "best", lists: true },
      { id: "finals", label: "Finals", path: "finals", lists: true },
      { id: "events", label: "Events", path: "events", lists: true },
    ],
  },
  { label: "Game", pages: [{ id: "guess", label: "Game", path: "guess" }] },
];

/** About has no data to look up, so it sits apart, on the left. */
export const ABOUT: Group = { label: "About", pages: [{ id: "about", label: "About", path: "about" }] };

/** Pages about one thing, reached from a name. They have no link here, but belong to a page that has. */
const PART_OF: Record<string, { home: string; lists?: boolean }> = {
  player: { home: "ratings" },
  event: { home: "events", lists: true },
};

/** Has the bar, but belongs nowhere: GitHub Pages shows it for a wrong address. */
const NOT_FOUND = "404";

interface Place {
  /** The page that is lit up: this one, or the one it belongs to. */
  home: string;
  /** The group of that page. */
  group: Group | null;
  /** Both / Men / Women comes into the bar, so keep its room. */
  lists: boolean;
}

/** Where a page belongs. Null for a page without a top bar. */
export function placeOf(id: string): Place | null {
  if (id === NOT_FOUND) return { home: id, group: null, lists: false };
  const part = PART_OF[id];
  const home = part?.home ?? id;
  for (const group of [...GROUPS, ABOUT]) {
    const page = group.pages.find((each) => each.id === home);
    if (page) return { home, group, lists: Boolean((part ?? page).lists) };
  }
  return null;
}
