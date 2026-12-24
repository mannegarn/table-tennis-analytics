import { expect, it } from "vitest";
import { resultTitle } from "./guess-view";

it("says who won, with the higher score first", () => {
  expect(resultTitle({ you: 8, ratings: 7 })).toBe("You beat the ratings, 8 to 7");
  expect(resultTitle({ you: 4, ratings: 7 })).toBe("The ratings beat you, 7 to 4");
  expect(resultTitle({ you: 7, ratings: 7 })).toBe("A draw: 7 each");
});
