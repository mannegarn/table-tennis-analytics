// Numbers, dates and words the way the pages show them. A new format goes here, so
// two pages never write the same thing in two ways.

// ---------- Numbers ----------

const wholeFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const decimalFormat = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const percentFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

/** 2430.7 -> "2,431". For counts and ratings. */
export function formatWhole(value: number): string {
  return wholeFormat.format(value);
}

/** Always one decimal: 2430.7 -> "2,430.7". For changes in rating and expected wins. */
export function formatDecimal(value: number): string {
  return decimalFormat.format(value);
}

/**
 * Expected wins of both players, "0.8–4.2". The two always add up to the whole number of
 * matches: rounded one by one they could say 0.9–4.2 for 5 matches.
 */
export function formatExpected(own: number, other: number): string {
  const shown = Math.round(own * 10) / 10;
  return `${formatDecimal(shown)}–${formatDecimal(Math.abs(Math.round(own + other) - shown))}`;
}

/** With a plus or minus sign: 12.3 -> "+12.3", -4 -> "−4.0". */
export function formatSigned(value: number): string {
  return `${value >= 0 ? "+" : "−"}${formatDecimal(Math.abs(value))}`;
}

/** 207 -> "+207", -104 -> "−104". */
export function formatWholeSigned(value: number): string {
  return `${value >= 0 ? "+" : "−"}${formatWhole(Math.abs(value))}`;
}

/** 87.23 -> "87.2%", 50 -> "50%". */
export function formatPercent(value: number): string {
  return `${percentFormat.format(value)}%`;
}

/** A chance from 0 to 1 as a whole percentage: 0.573 -> "57%". */
export function formatChance(chance: number): string {
  return `${Math.round(chance * 100)}%`;
}

/** countOf(1, "match", "matches") -> "1 match", countOf(1200, ...) -> "1,200 matches". */
export function countOf(count: number, one: string, many: string): string {
  return `${formatWhole(count)} ${count === 1 ? one : many}`;
}

/** Rating change as an arrow and a number, with a class for its colour. */
export function formText(trend: number): { text: string; className: string } {
  const rounded = Math.round(trend * 10) / 10;
  if (rounded === 0) return { text: "±0", className: "" };
  return rounded > 0
    ? { text: `▲ ${formatDecimal(rounded)}`, className: "up" }
    : { text: `▼ ${formatDecimal(-rounded)}`, className: "down" };
}

/** Sets as "4–1". flip puts the other player's sets first. Text in another shape stays as it is. */
export function formatScore(score: string | null, flip = false): string {
  const sets = /^(\d+)-(\d+)$/.exec(score ?? "");
  if (!sets) return score ?? "";
  const [, own, other] = sets;
  return flip ? `${other}–${own}` : `${own}–${other}`;
}

// ---------- Dates ----------
// The data has days without a time. UTC keeps the day right everywhere.

const dateFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });
const longDateFormat = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" });

/** "2026-03-12" -> "12 Mar 2026". */
export function formatDate(iso: string | null): string {
  return iso ? dateFormat.format(new Date(iso)) : "Unknown date";
}

const dayFormat = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

/** "2026-03-12" -> "12 Mar". Only where the year is clear from what stands around it. */
export function formatDay(iso: string): string {
  return dayFormat.format(new Date(iso));
}

/** "13–17 May 2024", or "28 Aug 2022 – 9 Jul 2023". */
export function formatDates(start: string, end: string): string {
  return dateFormat.formatRange(new Date(start), new Date(end));
}

/** "2026-12-20" -> "20 December 2026". */
export function formatLongDate(iso: string): string {
  return longDateFormat.format(new Date(iso));
}

/** "20 November – 20 December 2026". */
export function formatLongDates(start: string, end: string): string {
  return longDateFormat.formatRange(new Date(start), new Date(end));
}

const monthFormat = new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });

/** "2022-10-31" or "2022-10" -> "Oct 2022". */
export function formatMonth(iso: string): string {
  return monthFormat.format(new Date(iso));
}

const monthNameFormat = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });

/** "2022-10" -> "Oct". Only where the year stands above it. */
export function formatMonthName(iso: string): string {
  return monthNameFormat.format(new Date(iso));
}

const longMonthFormat = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });

/** "2022-10" or "2022-10-31" -> "October 2022". */
export function formatLongMonth(iso: string): string {
  return longMonthFormat.format(new Date(iso));
}

/** "Oct 2022 – Apr 2023", or "Oct 2022" for one month. */
export function formatMonths(start: string, end: string): string {
  return monthFormat.formatRange(new Date(start), new Date(end));
}

// ---------- Words ----------

/** "highest first" -> "Highest first". */
export function capitalise(text: string): string {
  return `${text.slice(0, 1).toUpperCase()}${text.slice(1)}`;
}

/** Country words that are not simply a capital and small letters. */
const COUNTRY_WORDS: Record<string, string> = {
  Usa: "USA",
  Dpr: "DPR",
  "D'ivoire": "d'Ivoire",
  And: "and",
  Of: "of",
  The: "the",
};

/** "CHINESE TAIPEI" -> "Chinese Taipei". Names already in mixed case stay as they are. */
export function titleCase(name: string): string {
  if (name !== name.toUpperCase()) return name;
  return name
    .toLowerCase()
    .replace(/(^|[\s\-(/])(\p{L})/gu, (_, before: string, letter: string) => before + letter.toUpperCase())
    .replace(/[^\s\-(/),]+/g, (word) => COUNTRY_WORDS[word] ?? word);
}

/** "Beijing, China". The city is left out if the country says it too: "Singapore", "Macao, China". */
export function formatPlace(city: string | null, country: string | null): string {
  const saysBoth = city !== null && country !== null && `${country},`.startsWith(`${city},`);
  return [saysBoth ? null : city, country].filter(Boolean).join(", ");
}

/** Letters that are not a plain letter with an accent, so normalize() leaves them as they are. */
const PLAIN_LETTERS: Record<string, string> = { ł: "l", ø: "o", đ: "d", ı: "i", æ: "ae", œ: "oe", ß: "ss" };

/** Lower case without accents, for searching: "Truls MÖREGÅRDH" -> "truls moregardh". */
export function plainText(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[łøđıæœß]/g, (letter) => PLAIN_LETTERS[letter] ?? letter);
}
