// The sound of a ball on a wooden table, made in code. A short, dry "tock": a click of about a
// millisecond, and a few tones of the table and the hollow ball that die out within 60.

/** The tones: how high (Hz), how loud, and how long until a third is left (seconds). */
const TONES: readonly [frequency: number, level: number, decay: number][] = [
  [430, 0.32, 0.012],
  [930, 0.8, 0.009],
  [1510, 0.75, 0.0065],
  [2680, 0.8, 0.0042],
  [4350, 0.8, 0.0028],
  [7400, 0.7, 0.0018],
];
const CLICK = { level: 0.8, decay: 0.0009 };
const SECONDS = 0.09;
/** The bounce does not start at once: the ball is pressed flat first. */
const PRESS = 0.0004;

/**
 * The sound as samples between -1 and 1. Hardness is 0 for a ball that drops from the hand, 1 for a
 * hard shot: louder, and with more of the high tones.
 */
export function tock(rate: number, hardness: number, random: () => number): Float32Array<ArrayBuffer> {
  const samples = new Float32Array(Math.ceil(rate * SECONDS));
  const near = (): number => 1 + (random() - 0.5) * 0.07; // No two bounces are quite the same.
  const tones = TONES.map(([frequency, level, decay]) => ({
    turn: 2 * Math.PI * frequency * near(),
    level: level * near() * (0.35 + 0.65 * hardness) ** (frequency / 2500),
    decay: decay * near(),
  }));
  const click = CLICK.level * (0.3 + 0.7 * hardness);
  let before = 0;
  let loudest = 0;
  for (let i = 0; i < samples.length; i++) {
    const t = i / rate;
    let value = 0;
    for (const { turn, level, decay } of tones) value += level * Math.sin(turn * t) * Math.exp(-t / decay);
    // Noise without its low part: the difference between two samples.
    const noise = random() * 2 - 1;
    value += click * (noise - before) * Math.exp(-t / CLICK.decay);
    before = noise;
    samples[i] = value * Math.min(t / PRESS, 1);
    loudest = Math.max(loudest, Math.abs(samples[i]!));
  }
  const loudness = (0.18 + 0.67 * hardness) / loudest;
  return samples.map((sample, i) => sample * loudness * Math.min((samples.length - i) / (0.01 * rate), 1));
}

/**
 * The wheels on the floor: a low rumble with rattles, as loud as the table is fast.
 * speed is from 0 to 1, at a moment from 0 to 1 of the way.
 */
export function rumble(
  rate: number,
  seconds: number,
  speed: (part: number) => number,
  random: () => number,
): Float32Array<ArrayBuffer> {
  const samples = new Float32Array(Math.ceil(rate * seconds));
  const smooth = 1 - Math.exp((-2 * Math.PI * 170) / rate); // Only the part below about 170 Hz.
  let low = 0;
  let lower = 0;
  let rattle = 0;
  let since = 0;
  for (let i = 0; i < samples.length; i++) {
    const fast = Math.min(Math.max(speed(i / samples.length), 0), 1);
    low += smooth * (random() * 2 - 1 - low);
    lower += smooth * (low - lower);
    // About 14 joints in the floor per second at full speed.
    if (random() < (14 * fast) / rate) {
      rattle = 0.5 + 0.5 * random();
      since = 0;
    }
    const t = since++ / rate;
    const knock =
      rattle * Math.exp(-t / 0.018) * (Math.sin(2 * Math.PI * 210 * t) + 0.5 * Math.sin(2 * Math.PI * 640 * t));
    const edge = Math.min(i, samples.length - 1 - i) / (0.02 * rate); // No click at the start and the end.
    samples[i] = Math.max(-1, Math.min(1, fast * (3 * lower + 0.16 * knock) * Math.min(edge, 1)));
  }
  return samples;
}

/** Plays the bounces and the wheels. Without sound on this device it does nothing. */
export class Sound {
  private context: AudioContext | undefined;
  private readonly playing = new Set<AudioBufferSourceNode>();
  /** Goes up at every stop, so a sound that still waits knows it is not wanted any more. */
  private stops = 0;

  /** Browsers only allow sound that starts in a press or a key, so call this there. */
  wake(): void {
    try {
      this.context ??= new AudioContext({ latencyHint: "interactive" });
      if (this.context.state !== "running") this.context.resume().catch(() => undefined);
    } catch {
      // No sound on this device. The ball flies without it.
    }
  }

  /** Play a bounce at this moment (performance.now()). side is -1 for the left, 1 for the right. */
  playAt(moment: number, hardness: number, side: number): void {
    void this.start(moment, side, (rate) => tock(rate, Math.min(Math.max(hardness, 0), 1), Math.random));
  }

  /** The wheels, from now on, for so many seconds. */
  roll(seconds: number, speed: (part: number) => number): void {
    void this.start(performance.now(), 0, (rate) => rumble(rate, seconds, speed, Math.random));
  }

  private async start(moment: number, side: number, make: (rate: number) => Float32Array<ArrayBuffer>): Promise<void> {
    const { context, stops } = this;
    if (!context) return;
    if (context.state !== "running") await context.resume().catch(() => undefined);
    // Too late, stopped in the meantime, or not allowed: better no sound than one at the wrong moment.
    const wait = (moment - performance.now()) / 1000;
    if (context.state !== "running" || stops !== this.stops || wait < -0.06) return;
    const samples = make(context.sampleRate);
    const buffer = context.createBuffer(1, samples.length, context.sampleRate);
    buffer.copyToChannel(samples, 0);
    const source = new AudioBufferSourceNode(context, { buffer });
    source.connect(new StereoPannerNode(context, { pan: side * 0.5 })).connect(context.destination);
    // Phones and wireless headphones play late, so start that much earlier.
    const late = context.outputLatency || context.baseLatency || 0;
    source.start(context.currentTime + Math.max(wait - late, 0));
    this.playing.add(source);
    source.onended = () => this.playing.delete(source);
  }

  /** For a shot that is broken off. */
  stop(): void {
    this.stops++;
    for (const source of this.playing) source.stop();
    this.playing.clear();
  }
}
