// Which pages there are, and how they are grouped in the top bar and the small tabs under it.
//
// The build reads this too (shell-html.ts), so it uses nothing from the browser.

export const GITHUB_URL = "https://github.com/mannegarn/table-tennis-analytics";
export const STREAMLIT_URL = "https://pingpongstats.streamlit.app/";

export interface PageLink {
  /** The name of its file in html/, and "ratings" for index.html. */
  id: string;
  /** On its small tab, in the second row. */
  label: string;
  /** Shown there instead on phones, where all tabs of a group have to fit beside each other. */
  short?: string;
  /** The address, after the address of the site. */
  path: string;
  /** In "Back to …", if its label makes no sense there. */
  called?: string;
  /** Has lists of men and women, so it has Both / Men / Women. */
  lists?: true;
  /** Not with one of these in the address: then the page is about one player, or two. */
  listsUnless?: readonly string[];
}

export interface Group {
  /** In the top bar. */
  label: string;
  /** Shown on the narrowest phones instead. */
  short?: string;
  /** One page: a link. More: a button that opens a tray with a small tab for each. */
  pages: readonly PageLink[];
}

/** The links and drop-downs in the top bar, and the pages behind each. A new page is one line here. */
export const GROUPS: readonly Group[] = [
  {
    label: "Ratings",
    pages: [
      { id: "ratings", label: "Players", path: "", called: "the ratings", lists: true },
      { id: "countries", label: "Countries", path: "countries", lists: true },
      { id: "leagues", label: "Leagues", path: "leagues", lists: true },
      {
        id: "consistency",
        label: "Consistency",
        short: "Steady",
        path: "consistency",
        called: "consistency",
        lists: true,
      },
      {
        id: "distributions",
        label: "Distributions",
        short: "Spread",
        path: "distributions",
        called: "distributions",
        lists: true,
      },
    ],
  },
  {
    label: "Stats",
    pages: [
      { id: "records", label: "All time", path: "records", called: "the records", lists: true },
      { id: "years", label: "By year", short: "Years", path: "years", called: "the best of the year", lists: true },
      {
        id: "recent",
        label: "Last 30 days",
        short: "30 days",
        path: "recent",
        called: "the last 30 days",
        lists: true,
      },
      { id: "best", label: "Best against", short: "Best vs", path: "best", lists: true },
      { id: "finals", label: "Winners", path: "finals", called: "the winners", lists: true, listsUnless: ["player"] },
      { id: "events", label: "Events", path: "events", lists: true },
    ],
  },
  {
    label: "Head to head",
    short: "H2H",
    pages: [{ id: "h2h", label: "Head to head", path: "h2h", lists: true, listsUnless: ["player", "compare"] }],
  },
];

/** About has no players to look up, so it sits apart, on the left. Its pages are in a pane (about-pane.ts), not in a tray. */
export const ABOUT: Group = {
  label: "About",
  pages: [
    { id: "about", label: "Project", path: "about" },
    { id: "how-it-works", label: "How the ratings work", path: "how-it-works" },
    { id: "coverage", label: "Data", path: "coverage" },
  ],
};

/** Pages about one thing, reached from a name. They have no link here, but belong to a page that has. */
const PART_OF: Record<string, { home: string; called: string; lists?: boolean }> = {
  player: { home: "ratings", called: "the player" },
  event: { home: "events", called: "the event", lists: true },
};

/** Has the bar, but belongs nowhere: GitHub Pages shows it for a wrong address. */
const NOT_FOUND = "404";

interface Place {
  /** The page that is lit up: this one, or the one it belongs to. */
  home: string;
  /** The group of that page. */
  group: Group | null;
  /** It has Both / Men / Women. */
  lists: boolean;
  listsUnless: readonly string[];
}

/** What to call a page in "Back to …", by its address after that of the site. Undefined for About and pages without a bar. */
export function calledInBack(path: string): string | undefined {
  const pages = GROUPS.flatMap((group) => group.pages);
  const page = pages.find((each) => each.path === path);
  return page ? (page.called ?? page.label) : PART_OF[path]?.called;
}

/** Where a page belongs. Null for a page without a top bar. */
export function placeOf(id: string): Place | null {
  if (id === NOT_FOUND) return { home: id, group: null, lists: false, listsUnless: [] };
  const part = PART_OF[id];
  const home = part?.home ?? id;
  for (const group of [...GROUPS, ABOUT]) {
    const page = group.pages.find((each) => each.id === home);
    if (!page) continue;
    // A page about one thing has its own address, so the words of its home page say nothing there.
    const listsUnless = part ? [] : (page.listsUnless ?? []);
    return { home, group, lists: Boolean((part ?? page).lists), listsUnless };
  }
  return null;
}
