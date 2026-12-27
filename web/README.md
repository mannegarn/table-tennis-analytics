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

| Rule                                                                                                | Why                                                                                                 | Checked by                        |
| --------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- | --------------------------------- |
| A page never uses another page. Code that two pages need moves to a shared folder                   | A change to one page cannot break another                                                           | Biome                             |
| Only `data/load.ts` downloads data                                                                  | If the data moves to an API or another server, one file changes, plus the preload lines in the HTML | `structure.test.ts`               |
| Build page parts with `el()`, and fixed icons with `svgIcon()`. Never use `innerHTML` anywhere else | Text from the data can then never run as code                                                       | `structure.test.ts`               |
| Load the chart with `chartPanel()` or `lazyChart()`                                                 | It is over 500 kB, so pages must not wait for it                                                    | `structure.test.ts`               |
| `main.ts` imports `@/styles/index.css` first and its own CSS last                                   | The order decides which style wins                                                                  | `structure.test.ts`               |
| Every field in the JSON is in `data/schema.ts`                                                      | A change in the Python export fails a test, not the live page                                       | `real-data.test.ts`               |
| A value that Python also has must be the same on both sides                                         | Both sites must show the same numbers                                                               | `tests/unit/test_web_contract.py` |

## Where does CSS go?

- One page uses it: that page's CSS file.
- One component uses it: the CSS file next to that component. The component imports it, so it comes along by itself.
- Every page uses it: `src/styles/`. Colours, sizes and fonts are variables in `tokens.css`.

Never copy a style from another page. Move it to a component, or to `src/styles/`.

## Add a page

1. Copy `html/recent.html` to `html/<name>.html`. Change the title, the description, the data file to fetch early and the script.
2. Add `src/pages/<name>/main.ts`. Call `startPage()`, which does the top bar, the footer, "Loading" and errors. `src/pages/recent/main.ts` is the shortest example.
3. Add the page to `PageId` and `PAGES` in `src/components/shell.ts`. A page that is not in the top bar goes in `PART_OF` there, with the page it belongs to.
4. Add it to `PAGES` in `browser-tests/site.ts`. It is then tested at computer and phone size, in light and dark. A page that needs an ID in the address, such as `event`, also has a `query` there.

The build finds the HTML file by itself.

A page with a list for the men and one for the women uses `rankedLists()` from `src/components/ranked-lists.ts`. It brings the sliding lists and Both / Men / Women in the top bar. `src/pages/leagues/main.ts` is an example.

## Add or change data

1. Change `app/export_web_data.py`, then run `make web-data`.
2. Change the shape in `src/data/schema.ts`. The TypeScript types follow from it.
3. For a new file, also add its type to `src/data/types.ts`, a function to `src/data/load.ts` and a check to `src/data/real-data.test.ts`.

## Checks

`make web-check` runs all of these. GitHub runs them on every push to `main` and every pull request, and again before the site is published.

| Command in `web/`      | What it checks                                                                                                                   |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `npm run lint`         | Style, common mistakes and the folder rule (Biome). `npm run format` fixes what it can                                           |
| `npm test`             | The sums, the rules above, and the real JSON files                                                                               |
| `npm run build`        | Types, and that the site builds. It warns that the chart file is over 500 kB. That is ECharts itself, so the warning is expected |
| `npm run test:browser` | Each page in a real browser: it loads, shows no errors, and its main buttons work                                                |
