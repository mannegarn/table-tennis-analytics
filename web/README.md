# Web demo

A static site in plain TypeScript, built with Vite. The rating chart uses ECharts. There is no framework.

It reads only the JSON files in `public/data/`, which `make web-data` makes from `app/data/`. It never connects to the database.

## Commands

Run these from the main folder:

```sh
make web-data    # make the JSON files
make web-run     # open the site on this computer
make web-check   # every check below, in one go
```

Once per computer, first run `npm install` in `web/`. For the browser tests, also run `npx playwright install --with-deps chromium` there. It asks for your password to install system packages.

## Folders

| Folder              | What is in it                                                         | May use                               |
| ------------------- | --------------------------------------------------------------------- | ------------------------------------- |
| `html/`             | One small file per page. Its name is the page's address               |                                       |
| `src/pages/<page>/` | Everything only that page needs. `main.ts` starts the page            | All folders below, never another page |
| `src/components/`   | Page parts that more than one page uses, each with its own CSS        | `stats`, `data`, `lib`                |
| `src/stats/`        | Table tennis rules and sums: win chance, ranks, countries, leagues    | `data`, `lib`                         |
| `src/data/`         | Downloads the JSON (`load.ts`) and describes it (`schema.ts`)         | `lib`                                 |
| `src/lib/`          | Small helpers: building page parts, formats, links, theme             | `lib` only                            |
| `src/styles/`       | The look of the whole site: colours, base rules, table tennis touches |                                       |
| `src/head.html`     | The start of every page's `<head>`                                    |                                       |
| `browser-tests/`    | Tests that use the built site like a visitor                          |                                       |
| `public/`           | Files served as they are: pictures, `sw.js` and the JSON              |                                       |
| `design/`           | Source of the link preview picture. Not part of the site              |                                       |

`html/h2h.html` is the address `h2h`, and `html/index.html` is the start page. The other files at the top of `web/` are settings for the tools.

A page with many files can have folders of its own, such as `src/pages/ratings/months/`. The files in there use only each other and the shared folders, never `../`.

Each file says at its top what it does. `@/` means `src/`, so `@/lib/dom` is `src/lib/dom.ts`.

## Rules

Each rule has a check that fails if it is broken.

| Rule                                                                                                  | Why                                                                                                 | Checked by                        |
| ----------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- | --------------------------------- |
| A page never uses another page. Code that two pages need moves to a shared folder                     | A change to one page cannot break another                                                           | Biome                             |
| Only `data/load.ts` downloads data                                                                    | If the data moves to an API or another server, one file changes, plus the preload lines in the HTML | `structure.test.ts`               |
| Build page parts with `el()`, and fixed icons with `svgIcon()`. Never use `innerHTML` anywhere else   | Text from the data can then never run as code                                                       | `structure.test.ts`               |
| Load the chart with `chartPanel()` or `lazyChart()`                                                   | It is over 500 kB, so pages must not wait for it                                                    | `structure.test.ts`               |
| `main.ts` imports `@/styles/index.css` first and its own CSS last                                     | The order decides which style wins                                                                  | `structure.test.ts`               |
| Men and women always stand in two columns that slide, and more lists on a page are tabs: `listTabs()` | They look and move the same on every page, and every list starts at the same place                  | `structure.test.ts`               |
| Every field in the JSON is in `data/schema.ts`                                                        | A change in the Python export fails a test, not the live page                                       | `real-data.test.ts`               |
| A value that Python also has must be the same on both sides                                           | Both sites must show the same numbers                                                               | `tests/unit/test_web_contract.py` |

## Where does CSS go?

- One page uses it: that page's CSS file.
- One component uses it: the CSS file next to that component. The component imports it, so it comes along by itself.
- Every page uses it: `src/styles/`. Colours, sizes and fonts are variables in `tokens.css`, with opaque and high-contrast fallbacks for `prefers-reduced-transparency` and `prefers-contrast`. Shared styles use `rem` font sizes so browser text scaling works.

A box writes its corner in two lines: `border-radius: var(--radius)` (or `-s`, `-m`, `-l`) and `corner-shape: var(--corner)`. Pills (`999px`) and circles need only the first.

Never copy a style from another page. Move it to a component, or to `src/styles/`.

How wide the page gets is `--page-w` in `tokens.css`, and the space at its sides `--page-side`. The widths of a window at which the look changes are written out, as `@media` cannot read a variable. Use one of these before you add another:

| Width  | What changes there                                             |
| ------ | -------------------------------------------------------------- |
| 520px  | A phone: smaller letters and less space                        |
| 600px  | Below it, the filters and the months are a sheet at the bottom |
| 860px  | From here on the top bar is one row                            |
| 1020px | From here on the men and the women stand beside each other     |
| 1280px | From here on Both / Men / Women is in the top bar              |

A width that code needs too is the same in both files: `structure.test.ts` compares them. Add a new pair there.

## Look here before you write your own

| You need                                      | Use                                                                                     |
| --------------------------------------------- | --------------------------------------------------------------------------------------- |
| A number, date, score or chance as text       | `src/lib/format.ts`                                                                     |
| The address of a page                         | `src/lib/links.ts`                                                                      |
| A choice that stays in the address (`?sort=`) | `readChoice()` and `saveChoice()` in `src/lib/address.ts`                               |
| Items with the same key together              | `groupBy()` in `src/lib/group.ts`                                                       |
| Your own action on a link                     | Leave the click alone if `opensElsewhere()` in `src/lib/dom.ts` says so                 |
| A long list                                   | `renderInChunks()` in `src/lib/lazy.ts`. `listTabs()` does it for you                   |
| A row of buttons, or a menu                   | `choiceGroup()` and `choiceMenu()` in `src/components/`                                 |
| A window over the page                        | `popWindow()` in `src/components/pop-window.ts`: with Back, Escape and a click outside  |
| Another kind of dialog                        | `morphDialog()` in `src/components/morph.ts`: the motion, Escape and a click outside    |
| A window that is a sheet on phones            | `asSheet()` in `src/components/sheet.ts`: the bar to swipe down, and the ×              |
| The ratings and win chance of a match         | `matchOdds()` in `src/components/match-odds.ts`                                         |
| An error with "Try again" in a part of a page | `showErrorIn()` in `src/components/notice.ts`. `startPage()` does it for the whole page |

## Add a page

1. Copy `html/recent.html` to `html/<name>.html`. Change the title, the description, the data file to fetch early and the script.
2. Add `src/pages/<name>/main.ts`. Call `startPage()`, which does "Loading" and errors, and makes the top bar work. `src/pages/recent/main.ts` is the shortest example.
3. Add one line to `GROUPS` in `src/components/site-map.ts`: its ID (the name of its HTML file), the name on its small tab, and its address. It then has a tab under the top bar, beside the other pages of its group.
4. Add it to `PAGES` in `browser-tests/site.ts`, with its link or drop-down in the top bar (`nav`) and its small tab (`tab`). It is then tested at computer and phone size, in light and dark. A page that needs an ID in the address, such as `event`, also has a `query` there.

The top bar has one part per group, so it does not grow with every page. A group with one page, such as Head to head, is a link. A second page in it makes it a drop-down. The pages of About are not in a tray but in a pane on the left, a drop-down on computers (`about-pane.css`), which also says how new the data is. `about-pane.css` also styles optional `.about-notes` lists and standalone `.about-open` triggers outside `.topnav`. It is only there while it is open. The build reads the two dates from the data (`vite.config.ts`). A list says with `explained` which part of "How the ratings work" its small print links to. The parts are in `src/stats/rating-parts.ts`. The name of every rating is in `src/stats/rating-names.ts`: write points-rating, never rating by points. A page about one thing, such as a player or an event, gets no tab: it goes in `PART_OF`, with the page it belongs to.

The build finds the HTML file by itself. It also writes the top bar, the small tabs and the footer into it (`src/components/shell-html.ts`), so they show before any code runs. Restart `make web-run` after a change to those two files, `tabs-tray.ts` or `show-early.ts`.

The small tabs of each group are in a tray below its button (`src/components/tabs-tray.ts` opens and places it, `shell.css` draws it). A page shows the tray of its own group and always keeps the room for it, so the page never moves. A click on another button opens that one over the page, and a click on the button of an open tray closes it. The line round a button and its tray is one path, drawn again for each frame. The build writes that function into the page, so it can use nothing from outside itself (`structure.test.ts` checks that).

The game "Guess the winner" is off the site for now, but its code stays in `src/pages/guess/`. To bring it back: move `guess.html` from there to `html/`, add its line to `GROUPS` and to `PAGES`, set `WITH_GUESS_GAME = True` in `app/export_web_data.py`, and run `make web-data`. Its tests then run again by themselves.

`rally.html` is an easter egg behind the ball in the logo. It has no top bar and no data, so it is not in the site map.

### Men and women

Make one switch per page with `genderSwitch()`, and give the page's line in `GROUPS` `lists: true`, which puts the switch in the HTML, so it stays while the page and its data load (`src/components/show-early.ts` presses the right button). `listsUnless` names the addresses without lists, such as `finals?player=`. Then give all lists of the page to `listTabs(columns, lists)`. It makes everything around them, so a page only says which lists it has, what the words are and how one line looks:

- One tab per list. With one list there are no tabs. The chosen one is in the address (`?list=wins`).
- No choice of how many lines: every list is whole and draws 50 at a time, as you scroll (`src/lib/lazy.ts`). Little stands above it, so its first line is on the first screen of a phone. `list-tabs.spec.ts` checks that. An `intro` that only repeats the tab gets `plainIntro: true`, and phones leave it out.
- The heading of each panel says how many lines there are and the order. The order is a button that turns the list round, from best first to lowest first (`?dir=up`). It needs the `order` of the list in words: "highest … first" becomes "lowest … first" (`src/components/list-order.ts`, a new word goes there). A list that sorts itself, such as by date, gives its own with `ownOrder`.
- A list that shows only one side always comes with its other side: Better and Worse, or Most won and Runners-up. Risers and Fallers are made together by `changeLists()` (`src/components/change-lists.ts`), and `structure.test.ts` fails if a page makes its own.
- A list of players has the Filters of the Ratings page in the page header (`.page-head`), via `listTabs(columns, lists, { head })` and `placeHeadFilters()` (`src/components/player-filter.ts`), never inside a column heading. The list only says who each line is about, with `playersOf`. With filters on, a line keeps its place on the whole list. Filters include style, hand, grip, age, minimum match-rating (`?rating=`), matches played, ±, continent and country; they stay in the address (`?hand=Left&rating=2000`), so a page cannot use those names for something else (`src/stats/player-filters.ts`).
- One panel for the men and one for the women, as on the Ratings page: beside each other, or with room for one, two pages that slide.
- Everything in the middle. The small print (`hints`) opens from the "i" in the heading (`src/components/list-info.ts`), as nobody reaches the end of a long list.

| Kind of list   | For                                                          | Example                           |
| -------------- | ------------------------------------------------------------ | --------------------------------- |
| `factLines()`  | A player per line, with a number and a few facts             | `src/pages/years/years-view.ts`   |
| `rankedList()` | Anything else with a picture, a name and a number            | `src/pages/leagues/main.ts`       |
| `lineList()`   | Lines with a look of their own. The two above are made of it | `src/pages/event/match-lists.ts`  |
| `ownList()`    | Something that is not a list, such as a podium               | `src/pages/records/number-one.ts` |

Lines with the titles, wins or win rate of a player are ready in `src/components/player-lines.ts`. By year and Events use them.

To add a list to a page, add one of these to its array. Keep the name on the tab short: `list-tabs.spec.ts` checks that all tabs fit on a phone. After another choice on the page, such as another year, call `redraw()` with the new lists: the tab and the order stay.

The only exceptions are lines that are about one thing with a number for both, not a list of men or women: the tables on About > Data, the summary of a country on Ratings, and the numbers in the header of a page. `gender-columns.spec.ts` opens every page and checks that all these panels look the same.

A choice with more options than fit on two lines of a phone: `choiceMenu()` in `src/components/choice-menu.ts`. The page "Best vs" shows buttons on a wide screen and this menu on a phone. It is a real `<select>`. Chrome and Edge open our own list, on a phone as a sheet at the bottom; other browsers may show theirs.

Tabs inside a page: `pageTabs()` in `src/components/page-tabs.ts`. The player page uses it.

## Add or change data

1. Change `app/export_web_data.py`, then run `make web-data`.
2. Change the shape in `src/data/schema.ts`. The TypeScript types follow from it.
3. For a new file, also add its type to `src/data/types.ts`, a function to `src/data/load.ts` and a check to `src/data/real-data.test.ts`.

`leaderboard.json`, which every page with a player needs, has one list per field instead of one object per player. That makes it about a quarter smaller to download. `src/data/leaderboard-file.ts` puts the players together again, so the rest of the code never sees it.

## Checks

`make web-check` runs all of these. GitHub runs them on every push to `main` and every pull request, and again before the site is published.

| Command in `web/`      | What it checks                                                                                                                   |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `npm run lint`         | Style, common mistakes and the folder rule (Biome). `npm run format` fixes what it can                                           |
| `npm test`             | The sums, the rules above, and the real JSON files                                                                               |
| `npm run build`        | Types, and that the site builds. It warns that the chart file is over 500 kB. That is ECharts itself, so the warning is expected |
| `npm run test:browser` | Each page in a real browser: it loads, shows no errors, and its main buttons work                                                |
