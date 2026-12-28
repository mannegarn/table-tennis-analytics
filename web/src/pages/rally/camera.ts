// The camera: where a point of the table is on the screen. The view is that of the link preview
// picture (design/share-image.html): from one end, low over the table. A tall, narrow screen gets a
// camera that stands higher, so the whole table still fits.
//
// The camera looks straight ahead, so upright things stay upright, and the picture is shifted up or down.

import { TABLE, type Vec } from "./physics";

export interface Camera {
  width: number;
  height: number;
  /** Row of the screen at the height of the camera. */
  horizon: number;
  /** Pixels per metre, one metre away. */
  focal: number;
  /** How far the camera stands behind the near edge, and how high above the table. */
  back: number;
  eye: number;
  /** From the middle of the drawn ball to its edge, in metres. */
  ball: number;
}

/** Where the ball waits: on the near half, a little to the right, as in the picture. */
export const HOME = { x: 0.28, y: 0.58 };

/** The camera is never lower than in the picture. */
const LOWEST = 0.73;

const mix = (a: number, b: number, part: number): number => a + (b - a) * part;

export function cameraFor(width: number, height: number): Camera {
  // 0 for a wide screen, like the picture, 1 for a phone held upright.
  const tall = Math.min(Math.max((1.45 - width / height) / 0.75, 0), 1);
  const nearRow = mix(1.048, 0.885, tall) * height;
  const farRow = mix(0.62, 0.53, tall) * height;
  const nearWidth = mix(1.033, 0.93, tall) * width;
  const narrowing = mix(0.545, 0.6, tall); // The far edge, compared with the near one.

  const back = (TABLE.length * narrowing) / (1 - narrowing);
  const nearScale = nearWidth / TABLE.width;
  // On a very wide screen the table then ends higher up, else the net would hide its far edge.
  const eye = Math.max((nearRow - farRow) / (nearScale * (1 - narrowing)), LOWEST);
  const focal = nearScale * back;
  // The ball is drawn bigger than in real life, as in the picture. A true one would be a dot at the far end.
  const pixels = Math.min(Math.max(Math.min(width, height) * 0.054, 19), 46);
  const ball = (pixels * (back + HOME.y)) / focal;
  return { width, height, back, eye, focal, ball, horizon: nearRow - eye * nearScale };
}

/** How high the camera rises during a shot, at least. */
const LOOKOUT = 1.2;

/**
 * The camera during a shot. It rises, from 0 to 1, because from low down the net hides most of the
 * far half. The far edge moves down a little on the screen. A camera that is high already stays.
 */
export function raised(camera: Camera, part: number): Camera {
  const eye = Math.max(camera.eye, mix(camera.eye, LOOKOUT, part));
  const far = scaleAt(camera, TABLE.length);
  return { ...camera, eye, horizon: camera.horizon - (eye - camera.eye) * far * 0.85 };
}

/** Pixels per metre at this distance from the near edge. */
export const scaleAt = (camera: Camera, y: number): number => camera.focal / (camera.back + y);

export function project(camera: Camera, { x, y, z }: Vec): { x: number; y: number } {
  const scale = scaleAt(camera, y);
  return { x: camera.width / 2 + x * scale, y: camera.horizon + (camera.eye - z) * scale };
}

/** 1 seen from the side, 0 from straight above, for something on the table at this distance. */
export const uprightness = (camera: Camera, y: number): number =>
  (camera.back + y) / Math.hypot(camera.back + y, camera.eye);
