// The camera: where a point of the table is on the screen. The view is like that of the link preview
// picture (design/share-image.html): from one end, over the table. Unlike there, the whole table is in
// the picture, also its near edge: a table that is cut off looks like a page that should scroll.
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

/** Rows of the screen for the near and the far edge. Below is room for the hint, above for the title. */
const NEAR_ROW = 0.885;
const FAR_ROW = 0.53;
/** Widest near edge, compared with the height of the screen. Wider, and the net would hide the far half. */
const WIDEST = 1.2;

const mix = (a: number, b: number, part: number): number => a + (b - a) * part;

export function cameraFor(width: number, height: number): Camera {
  // 0 for a wide screen, like the picture, 1 for a phone held upright.
  const tall = Math.min(Math.max((1.45 - width / height) / 0.75, 0), 1);
  const nearRow = NEAR_ROW * height;
  const nearWidth = Math.min(mix(0.86, 0.93, tall) * width, WIDEST * height);
  const narrowing = mix(0.545, 0.6, tall); // The far edge, compared with the near one.

  const back = (TABLE.length * narrowing) / (1 - narrowing);
  const nearScale = nearWidth / TABLE.width;
  const eye = (nearRow - FAR_ROW * height) / (nearScale * (1 - narrowing));
  const focal = nearScale * back;
  // The ball is drawn bigger than in real life, as in the picture. A true one would be a dot at the far end.
  const pixels = Math.min(Math.max(Math.min(width, height) * 0.036, 12.5), 31);
  const ball = (pixels * (back + HOME.y)) / focal;
  return { width, height, back, eye, focal, ball, horizon: nearRow - eye * nearScale };
}

/** How high the camera rises during a shot, at least. */
const LOOKOUT = 1.12;

/**
 * The camera during a shot. It rises, from 0 to 1, because from low down the net hides most of the
 * far half. The table moves down a little on the screen, with its near edge still in the picture.
 * A camera that is high already stays.
 */
export function raised(camera: Camera, part: number): Camera {
  const eye = Math.max(camera.eye, mix(camera.eye, LOOKOUT, part));
  const far = scaleAt(camera, TABLE.length);
  return { ...camera, eye, horizon: camera.horizon - (eye - camera.eye) * far * 0.85 };
}

/** The table this much further away, on its wheels. */
export const wheeled = (camera: Camera, metres: number): Camera => ({ ...camera, back: camera.back + metres });

/** Pixels per metre at this distance from the near edge. */
export const scaleAt = (camera: Camera, y: number): number => camera.focal / (camera.back + y);

export function project(camera: Camera, { x, y, z }: Vec): { x: number; y: number } {
  const scale = scaleAt(camera, y);
  return { x: camera.width / 2 + x * scale, y: camera.horizon + (camera.eye - z) * scale };
}

/** 1 seen from the side, 0 from straight above, for something on the table at this distance. */
export const uprightness = (camera: Camera, y: number): number =>
  (camera.back + y) / Math.hypot(camera.back + y, camera.eye);
