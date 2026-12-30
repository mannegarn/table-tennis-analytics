import { expect, it } from "vitest";
import { groupBy } from "./group";

it("puts items with the same key together, in the order they come in", () => {
  const words = ["bat", "net", "ball", "nine", "bye"];
  expect([...groupBy(words, (word) => word[0])]).toEqual([
    ["b", ["bat", "ball", "bye"]],
    ["n", ["net", "nine"]],
  ]);
  expect(groupBy([], String).size).toBe(0);
});
