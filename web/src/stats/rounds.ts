// Names for the round codes in the match history.

const ROUND_NAMES: Record<string, string> = {
  F: "Final",
  SF: "Semi-final",
  QF: "Quarter-final",
  R16: "Round of 16",
  R32: "Round of 32",
  R64: "Round of 64",
  R128: "Round of 128",
  R256: "Round of 256",
  GROUP: "Group stage",
  QUAL: "Qualifying",
  BRONZE: "Bronze medal match",
  PLAYOFF: "Play-off",
  PLACEMENT: "Placement match",
  CONSOLATION: "Consolation match",
};

/** "SF" -> "Semi-final". Null for a normal league match, where it says nothing new. */
export function roundName(code: string | null): string | null {
  if (!code || code === "LEAGUE") return null;
  return ROUND_NAMES[code] ?? code;
}

/** Event and round of one match: "WTT Finals (Semi-final)", or just the event. */
export function eventWithRound(match: { event: string; round: string | null }): string {
  const round = roundName(match.round);
  return round ? `${match.event} (${round})` : match.event;
}
