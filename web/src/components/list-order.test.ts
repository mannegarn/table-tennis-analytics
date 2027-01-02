import { globSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import { turnedOrder } from "./list-order";

it("turns the words round", () => {
  expect(turnedOrder("highest win rate first")).toBe("lowest win rate first");
  expect(turnedOrder("most wins first")).toBe("fewest wins first");
  expect(turnedOrder("most one-sided first")).toBe("least one-sided first");
  expect(turnedOrder("most consistent first")).toBe("most streaky first");
  expect(turnedOrder("most streaky first")).toBe("most consistent first");
  expect(turnedOrder("lowest chance first")).toBe("highest chance first");
  expect(turnedOrder("in the order of the alphabet")).toBeNull();
});

it("knows the words of every list on the site", () => {
  const src = resolve(import.meta.dirname, "..");
  const orders = globSync("pages/**/*.ts", { cwd: src })
    .filter((file) => !file.endsWith(".test.ts"))
    .flatMap((file) => [...readFileSync(resolve(src, file), "utf8").matchAll(/\border: "([^"]+ first)"/g)])
    .map(([, order]) => order ?? "")
    .filter((order) => !order.startsWith("oldest")); // Those two lists turn round by themselves.
  expect(orders.length).toBeGreaterThan(20);
  expect(orders.filter((order) => turnedOrder(order) === null)).toEqual([]);
});
