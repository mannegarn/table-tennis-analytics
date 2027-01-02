// The order of a list the other way round: "highest win rate first" becomes "lowest win rate first".

const OPPOSITE: Record<string, string> = {
  most: "fewest",
  "most one-sided": "least one-sided",
  "most consistent": "most streaky",
  "most streaky": "most consistent",
  highest: "lowest",
  lowest: "highest",
  biggest: "smallest",
  smallest: "biggest",
  longest: "shortest",
  strongest: "weakest",
  best: "lowest",
  newest: "oldest",
};

/** Null if there is no word for it. list-order.test.ts says which words the lists of the site use. */
export function turnedOrder(order: string): string | null {
  // The longest words first, so "most one-sided" is not read as "most".
  const start = Object.keys(OPPOSITE)
    .sort((a, b) => b.length - a.length)
    .find((words) => order.startsWith(`${words} `));
  return start ? `${OPPOSITE[start]}${order.slice(start.length)}` : null;
}
