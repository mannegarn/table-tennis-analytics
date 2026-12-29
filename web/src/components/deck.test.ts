import { describe, expect, it } from "vitest";
import { catchUp, direction, follow, look, settle, springPath } from "./deck";

describe("follow", () => {
  it("is one to one between the pages, and resists past the ends", () => {
    expect(follow(0.4)).toBe(0.4);
    expect(follow(-0.2)).toBeLessThan(0);
    expect(follow(-0.2)).toBeGreaterThan(-0.12);
    expect(follow(-0.8)).toBeLessThan(follow(-0.2)); // Further, but slower.
    expect(follow(50)).toBeLessThan(1.3); // Never past the limit.
  });
});

describe("look", () => {
  it("puts the pages side by side with the gap between them", () => {
    expect(look(0, 0, 343, 8)).toMatchObject({ x: 0, y: 0, stretch: 1, shade: 0 });
    expect(look(1, 0, 343, 8).x).toBe(351);
    expect(look(0, 1, 343, 8).x).toBe(-351);
    expect(look(1, 1, 343, 8)).toMatchObject({ x: 0, y: 0, stretch: 1, shade: 0 });
  });

  it("puts the other page lower and in shadow, halfway through half as much", () => {
    const back = look(1, 0, 343, 8);
    expect(back.shade).toBe(1);
    expect(back.y).toBeGreaterThan(0);
    expect(look(1, 0.5, 343, 8)).toMatchObject({ y: back.y / 2, shade: 0.5 });
    expect(look(1, -0.1, 343, 8).shade).toBe(1); // A pull does not go darker.
  });

  it("stretches the end page and keeps the gap", () => {
    const [men, women] = [look(0, -0.1, 343, 8), look(1, -0.1, 343, 8)];
    expect(men.stretch).toBeGreaterThan(1);
    expect(women.stretch).toBe(1);
    expect(women.x - (men.x + 343 * men.stretch)).toBeCloseTo(8);
    // Pulled left at the women: the right edge holds, so the left edge moves out.
    const [m, w] = [look(0, 1.1, 343, 8), look(1, 1.1, 343, 8)];
    expect(w.x - (m.x + 343)).toBeCloseTo(8);
    expect(w.x + 343 * w.stretch).toBeLessThan(343);
  });
});

describe("settle", () => {
  it("goes on after a long swipe and back after a short one", () => {
    expect(settle(0, 0.4, 0)).toBe(1);
    expect(settle(0, 0.2, 0)).toBe(0);
    expect(settle(1, 0.6, 0)).toBe(0);
    expect(settle(1, 0.8, 0)).toBe(1);
  });

  it("follows a flick, and a pull past the end stays", () => {
    expect(settle(0, 0.05, -0.8)).toBe(1);
    expect(settle(0, 0.4, 0.8)).toBe(0);
    expect(settle(0, -0.2, 0)).toBe(0);
    expect(settle(1, 1.2, 0)).toBe(1);
  });
});

describe("springPath", () => {
  it("ends exactly on the page, and a tap never overshoots", () => {
    const path = springPath(0, 1, 0, 1);
    expect(path.at(-1)).toBe(1);
    expect(Math.max(...path)).toBeLessThanOrEqual(1);
    expect((path.length - 1) * (1000 / 60)).toBeLessThan(720);
  });

  it("a hard flick overshoots only a little", () => {
    const most = Math.max(...springPath(0.3, 1, 0.008, 0.8));
    expect(most).toBeGreaterThan(1);
    expect(most).toBeLessThan(1.12);
  });
});

describe("direction", () => {
  it("a thumb that starts a little downwards can still swipe", () => {
    expect(direction(-5, 6)).toBeNull();
    expect(direction(-14, 9)).toBe("across");
  });

  it("up and down scrolls the page", () => {
    expect(direction(3, 15)).toBe("scroll");
    expect(direction(-12, -20)).toBe("scroll");
  });

  it("waits for the first pixels", () => {
    expect(direction(4, 0)).toBeNull();
    expect(direction(6, 0)).toBe("across");
  });
});

describe("catchUp", () => {
  it("starts without a jump, and is under the finger soon", () => {
    expect(catchUp(0, -15)).toBeCloseTo(0);
    expect(catchUp(-80, -15)).toBe(-95);
    expect(catchUp(-200, -15)).toBe(-215);
  });

  it("only ever goes the way of the finger", () => {
    const way = Array.from({ length: 30 }, (_, i) => catchUp(-10 * i, -15));
    for (let i = 1; i < way.length; i++) expect(way[i]!).toBeLessThan(way[i - 1]!);
  });
});
