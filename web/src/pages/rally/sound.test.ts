import { describe, expect, it } from "vitest";
import { rumble, tock } from "./sound";

const RATE = 48_000;
/** Always the same "chance", so a failure can be repeated. */
function chance(): () => number {
  let seed = 7;
  return () => {
    seed = (seed * 48271) % 2147483647;
    return seed / 2147483647;
  };
}
const peak = (samples: Float32Array): number => samples.reduce((most, each) => Math.max(most, Math.abs(each)), 0);
const energy = (samples: Float32Array): number => samples.reduce((sum, each) => sum + each * each, 0);
/** The part of the sound that changes quickly from one sample to the next. */
const brightness = (samples: Float32Array): number =>
  energy(samples.map((each, i) => each - (samples[i - 1] ?? 0))) / energy(samples);

describe.each([0, 0.5, 1])("the sound of a bounce with hardness %d", (hardness) => {
  const samples = tock(RATE, hardness, chance());

  it("is short and dry: loudest in the first 2 ms, nearly gone after 40", () => {
    const loudest = samples.findIndex((each) => Math.abs(each) === peak(samples));
    expect(loudest / RATE).toBeLessThan(0.002);
    expect(energy(samples.slice(0.04 * RATE)) / energy(samples)).toBeLessThan(0.01);
    expect(samples.length / RATE).toBeLessThan(0.1);
  });

  it("starts and ends at zero, so there is no extra click, and is never too loud", () => {
    expect(samples[0]).toBeCloseTo(0, 9);
    expect(Math.abs(samples.at(-1)!)).toBeLessThan(1e-4);
    expect(peak(samples)).toBeLessThan(0.9);
  });
});

it("a harder bounce is louder and brighter", () => {
  const [soft, hard] = [tock(RATE, 0.1, chance()), tock(RATE, 1, chance())];
  expect(peak(hard)).toBeGreaterThan(2 * peak(soft));
  expect(brightness(hard)).toBeGreaterThan(brightness(soft));
});

it("two bounces are never quite the same", () => {
  const random = chance();
  expect(tock(RATE, 1, random)).not.toEqual(tock(RATE, 1, random));
});

describe("the sound of the wheels", () => {
  const samples = rumble(RATE, 1, (part) => part, chance());

  it("lasts as long as asked, gets louder with the speed, and starts and ends without a click", () => {
    expect(samples).toHaveLength(RATE);
    expect(energy(samples.subarray(RATE * 0.6))).toBeGreaterThan(4 * energy(samples.subarray(0, RATE * 0.4)));
    expect(samples[0]).toBeCloseTo(0);
    expect(samples.at(-1)).toBeCloseTo(0);
    expect(peak(samples)).toBeLessThanOrEqual(1);
  });
});
