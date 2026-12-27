import { describe, expect, it } from "vitest";
import { monthSwitch } from "./month-switch";

/** A switch whose downloads arrive, or fail, when the test says so. */
function setUp(shown: string | null = null) {
  const waiting = new Map<string, { arrive: () => void; fail: () => void }>();
  const log: string[] = [];
  const ask = monthSwitch(
    shown,
    (month) =>
      new Promise<string>((resolve, reject) => {
        waiting.set(month, { arrive: () => resolve(month), fail: () => reject(new Error(`no ${month}`)) });
      }),
    {
      onAsk: (month) => log.push(`ask ${month}`),
      onShow: (file) => log.push(`show ${file}`),
      onFail: (error, failed, before) => log.push(`${(error as Error).message}: ${failed} failed, still ${before}`),
    },
  );
  return { ask, waiting, log };
}

describe("monthSwitch", () => {
  it("shows a month once it is here, and today at once", async () => {
    const { ask, waiting, log } = setUp();
    const asked = ask("2024-05");
    expect(log).toEqual(["ask 2024-05"]);
    waiting.get("2024-05")?.arrive();
    await asked;
    await ask(null);
    expect(log).toEqual(["ask 2024-05", "show 2024-05", "ask null", "show null"]);
  });

  it("ends on the last month asked for, in whatever order they arrive", async () => {
    const { ask, waiting, log } = setUp();
    const asked = ["2024-05", "2024-06", "2024-07"].map((month) => ask(month));
    waiting.get("2024-07")?.arrive();
    waiting.get("2024-05")?.arrive();
    waiting.get("2024-06")?.fail();
    await Promise.all(asked);
    expect(log.filter((line) => !line.startsWith("ask"))).toEqual(["show 2024-07"]);
  });

  it("stays on today when a month arrives after Back to today", async () => {
    const { ask, waiting, log } = setUp("2024-04");
    const asked = ask("2024-05");
    await ask(null);
    waiting.get("2024-05")?.arrive();
    await asked;
    expect(log.at(-1)).toBe("show null");
  });

  it("says which month failed and which one is still there, and a second try works", async () => {
    const { ask, waiting, log } = setUp("2024-04");
    const asked = ask("2024-05");
    waiting.get("2024-05")?.fail();
    await asked;
    expect(log.at(-1)).toBe("no 2024-05: 2024-05 failed, still 2024-04");
    const again = ask("2024-05");
    waiting.get("2024-05")?.arrive();
    await again;
    expect(log.at(-1)).toBe("show 2024-05");
  });
});
