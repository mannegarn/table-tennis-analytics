// A small, slowly turning globe made of dots, drawn on a canvas. Countries that
// have hosted events get an orange ball, larger for more events. National
// leagues get a bright blue dot with a white ring. Drag to turn it.
//
// The land outlines are rough shapes drawn by hand for this page. They only
// decide which dots count as land, so they need no map file or library.
//
// Speed: it draws only while it is on screen, and stands still for people who
// ask for less motion.

type LonLat = readonly [number, number];

const LAND: readonly (readonly LonLat[])[] = [
  // Africa, Madagascar
  [[-17, 15], [-16, 21], [-13, 27], [-10, 30], [-6, 35.5], [0, 36], [10, 37], [11, 34], [20, 31], [24, 32], [32, 31], [35, 27], [37, 21], [40, 15], [43, 11.5], [51, 11.8], [48, 5], [42, -1], [39, -6], [40.5, -14], [35, -20], [35.5, -24], [32.5, -28], [28, -33], [20, -34.8], [17.5, -30], [14.5, -22], [12, -16], [13.5, -9], [9, -1], [9.5, 4], [5, 5], [-4, 5], [-8, 4.5], [-13, 8.5]],
  [[44, -16], [49.5, -12.5], [50, -16], [47, -25], [44, -24]],
  // Europe and Asia
  [[-9, 37], [-9, 43.5], [-1.5, 43.7], [-2, 47], [-4.5, 48.5], [2, 51], [8, 53.8], [8, 57], [10.5, 57.5], [11, 54], [20, 54.5], [24, 57.5], [24, 59.5], [30, 60], [23, 60], [21.5, 63], [25, 65.5], [22, 65.8], [17.5, 62], [18.5, 60], [16.5, 57], [13, 55.5], [11, 59], [6, 58.5], [5, 62], [14, 68], [25, 71], [40, 67.5], [41, 66.3], [34, 66.6], [38, 64.3], [44, 66.5], [46, 68], [60, 69], [68, 69], [72, 73], [80, 72.5], [95, 76], [105, 77.5], [113, 74], [130, 71.5], [140, 72.5], [160, 70], [180, 69], [180, 65], [178, 62.5], [164, 60], [162.5, 56], [157, 51], [156, 57], [163, 62], [155, 59.5], [142, 59], [136, 54.5], [141, 52.5], [140, 48], [135, 43.5], [130.5, 42.5], [127.5, 39.5], [129.5, 36], [126.5, 34.5], [126.5, 37.5], [125, 39.7], [121.5, 39], [118, 39], [122.5, 37.2], [119.5, 35], [122, 31], [120, 26.5], [114, 22.3], [109, 21.5], [106, 19.5], [109, 13], [107, 10.3], [105, 9], [102.5, 12.5], [100.5, 13.5], [99.5, 9.5], [103.5, 2], [103.5, 1.3], [101, 3], [98.5, 8.5], [97.5, 16.5], [94.3, 16], [91.5, 22.5], [87, 21.3], [80.3, 15.5], [80, 11.5], [77.5, 8], [73, 17], [72.5, 21.3], [69, 22], [66.7, 25], [57, 26], [51, 28], [48, 30], [50, 26.5], [51.5, 25], [54, 24.2], [56.3, 26.2], [59.7, 22.5], [55, 17.5], [44, 12.7], [39, 21.5], [35, 28], [34.3, 31.3], [36, 36.5], [30.5, 36.5], [27, 37], [26.5, 40.3], [29, 41.2], [35, 42], [41.5, 41.5], [37, 45], [38.5, 47], [33.5, 46], [30.5, 46], [28, 43.5], [28, 41.3], [24, 40.7], [23, 37], [21.5, 37.5], [19.5, 41.5], [13.5, 45.5], [12.5, 44], [18.5, 40], [16, 38], [12.3, 41.8], [9, 44.3], [3.3, 43.3], [3, 41.8], [0, 39], [-2, 36.8], [-5.5, 36]],
  // Britain, Ireland, Iceland
  [[-5.5, 50], [1.5, 51.2], [0.3, 53.5], [-2, 56], [-3, 58.6], [-6, 57], [-3.3, 54.5], [-5, 52]],
  [[-10, 52], [-6.3, 52.3], [-6, 55], [-9.5, 54]],
  [[-24, 65], [-20, 63.4], [-14, 65], [-16, 66.4], [-22, 66]],
  // Japan
  [[130.5, 31.5], [132, 33.8], [136, 33.8], [140.3, 35.3], [142, 39.5], [141, 41.4], [139.8, 39], [136.7, 37], [131, 34.5], [129.8, 33]],
  [[140, 42], [143.3, 42], [145.3, 43.3], [141.8, 45.4]],
  // South-east Asia: Taiwan, Philippines, Sumatra, Java, Borneo, Sulawesi, New Guinea
  [[120, 23], [121.5, 25.3], [122, 25], [121, 22]],
  [[120.3, 16], [122, 18.5], [124, 13], [126.3, 8], [125, 6], [122, 8], [121, 13]],
  [[95.5, 5.5], [104, -2], [105.8, -5.8], [102, -4]],
  [[105.5, -6], [114.5, -7.2], [114, -8.6], [106, -7.5]],
  [[109, 1.5], [113, 3.2], [117, 7], [119, 5], [117.5, 0.8], [116, -4], [110.5, -3]],
  [[119.5, -5], [119.7, 0.5], [125, 1.5], [121, -1], [122.5, -5]],
  [[131, -0.8], [137.5, -1.5], [145, -4.5], [150.5, -10.5], [143, -9], [138, -8.2], [133, -4]],
  // Australia, Tasmania, New Zealand
  [[114, -22], [122, -18], [126, -14], [130, -12], [136.7, -12], [136, -15.5], [140, -17.5], [142.5, -10.8], [146, -19], [153, -25.5], [153, -31], [150, -37.5], [144, -38.5], [138, -35.5], [131, -31.5], [124, -33.5], [115.5, -34.3], [115, -30]],
  [[145, -41], [148, -41], [147, -43.5]],
  [[173, -35], [178.3, -37.8], [175, -41.5], [174.5, -38.5]],
  [[172.7, -40.6], [174, -42], [170.5, -46], [166.7, -46]],
  // North America, Arctic islands, Greenland, Caribbean
  [[-168, 66], [-156, 71.2], [-140, 69.7], [-128, 70], [-115, 68], [-95, 68], [-94, 72], [-85, 69.5], [-81, 67], [-87, 64], [-94, 60.5], [-92.5, 57], [-82.5, 55], [-80, 51.3], [-78.7, 55], [-77, 60], [-78, 62.3], [-70, 61], [-65, 59], [-61, 56], [-55.7, 52.5], [-66, 50], [-64.5, 46.3], [-61, 46], [-66, 44], [-70.5, 43], [-70, 41.7], [-74, 40.5], [-76, 35.3], [-81, 31.5], [-80.2, 26], [-81.7, 26], [-83, 29.7], [-89.5, 30], [-94.5, 29.5], [-97.3, 27], [-97.5, 22], [-94.5, 18.2], [-90.7, 19.5], [-90, 21], [-87, 21.3], [-88.5, 16], [-83.5, 15], [-83.5, 11], [-79.5, 9.5], [-77.5, 8.5], [-80, 7.3], [-85.5, 10], [-91, 14], [-97, 15.7], [-105, 20], [-108, 25.5], [-114.5, 31.5], [-110, 23], [-115, 30], [-118, 34], [-124.3, 40.3], [-124, 47.5], [-130, 54.5], [-138, 59], [-150, 60], [-158, 57], [-164, 54.8], [-157.5, 59], [-165, 62], [-161, 64.5]],
  [[-62, 66], [-68, 62.8], [-78, 65], [-73, 68], [-89, 71], [-81, 73.7], [-68, 70]],
  [[-117, 73], [-105, 73], [-102, 69], [-115, 69]],
  [[-90, 77], [-64, 82.5], [-80, 83], [-95, 80]],
  [[-73, 78], [-60, 82], [-30, 83.5], [-18, 80], [-20, 73], [-40, 65], [-44, 60], [-52, 65], [-55, 70], [-60, 76]],
  [[-85, 22], [-80, 23.2], [-74.2, 20.2], [-77.7, 19.9]],
  [[-74, 18.3], [-73, 19.8], [-68.5, 18.7]],
  // South America
  [[-77.5, 8.5], [-72, 12], [-62, 10.7], [-51, 4.5], [-50, 0], [-44, -2.5], [-35, -5.5], [-35, -9], [-39, -14], [-39.5, -19], [-42, -23], [-48, -26], [-53.5, -34], [-57, -38], [-62, -39], [-65, -43], [-66, -47], [-69, -51], [-65.2, -54.8], [-71, -54], [-75, -50], [-73.5, -42], [-71.5, -30], [-70.3, -18.3], [-76.3, -13.8], [-81, -5], [-80, -0.5], [-77.3, 4]],
];
const CASPIAN: readonly LonLat[] = [[48, 45.5], [52.5, 45.5], [53, 40], [53.5, 37], [49.5, 37.5], [49.5, 41]];

/**
 * Where each host country's ball sits: [latitude, longitude] of a main city,
 * from the system timezone table (zone.tab). Rounded, as this is a picture.
 */
const HOSTS: Record<string, readonly [number, number]> = {
  ar: [-35, -58], at: [48, 16], au: [-34, 151], bg: [43, 23], br: [-24, -47], ch: [47, 9], cl: [-33, -71],
  cm: [4, 10], cn: [31, 121], cu: [23, -82], cz: [50, 14], de: [52, 13], dz: [37, 3], ec: [-2, -80],
  fi: [60, 25], fr: [49, 2], "gb-eng": [52, 0], hk: [22, 114], hr: [46, 16], hu: [48, 19], in: [23, 88],
  it: [42, 12], jo: [32, 36], jp: [36, 140], ke: [-1, 37], kr: [38, 127], kz: [43, 77], la: [18, 103],
  lb: [34, 36], mk: [42, 21], mn: [48, 107], mo: [22, 114], nc: [-22, 166], ng: [6, 3], nz: [-37, 175],
  om: [24, 59], pe: [-12, -77], pg: [-10, 147], ph: [15, 121], pl: [52, 21], pt: [39, -9], py: [-25, -58],
  qa: [25, 52], sa: [25, 47], se: [59, 18], sg: [1, 104], si: [46, 15], sk: [48, 17], th: [14, 101],
  tn: [37, 10], tr: [41, 29], us: [42, -88], uz: [41, 69], ve: [10, -67], xk: [43, 21], za: [-26, 28],
};

const DOTS = 4200; // Over the whole sphere; about a quarter of them are land.
const TURN_SECONDS = 70;
const TILT = (20 * Math.PI) / 180;
const START_LON = 60; // Europe, Africa and Asia face you first: most events are there.
const RADIANS = Math.PI / 180;

function inside(lon: number, lat: number, shape: readonly LonLat[]): boolean {
  let hit = false;
  let previous = shape[shape.length - 1];
  for (const point of shape) {
    if (previous) {
      const [x1, y1] = point;
      const [x2, y2] = previous;
      if (y1 > lat !== y2 > lat && lon < ((x2 - x1) * (lat - y1)) / (y2 - y1) + x1) hit = !hit;
    }
    previous = point;
  }
  return hit;
}

type Vec = readonly [number, number, number];

function toVec(lat: number, lon: number): Vec {
  const ring = Math.cos(lat * RADIANS);
  return [ring * Math.sin(lon * RADIANS), Math.sin(lat * RADIANS), ring * Math.cos(lon * RADIANS)];
}

/** Dots spread evenly over the sphere (a Fibonacci spiral), land only. */
function landDots(): Vec[] {
  const golden = 180 * (3 - Math.sqrt(5));
  const dots: Vec[] = [];
  for (let i = 0; i < DOTS; i++) {
    const lat = Math.asin(1 - (2 * (i + 0.5)) / DOTS) / RADIANS;
    const lon = ((i * golden) % 360) - 180;
    if (LAND.some((shape) => inside(lon, lat, shape)) && !inside(lon, lat, CASPIAN)) dots.push(toVec(lat, lon));
  }
  return dots;
}

/**
 * eventsByIso: how many events each host country had, by flagcdn code.
 * leagues: [latitude, longitude] of each national league.
 */
export function createGlobe(
  eventsByIso: ReadonlyMap<string, number>,
  leagues: readonly (readonly [number, number])[],
  label: string,
): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.className = "globe";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", label);
  const context = canvas.getContext("2d");
  if (!context) return canvas;
  const ctx = context;

  const land = landDots();
  const hosts = [...eventsByIso].flatMap(([iso, events]) => {
    const place = HOSTS[iso];
    return place ? [{ at: toVec(place[0], place[1]), size: 2.4 + Math.sqrt(events) * 0.6 }] : [];
  });
  const leagueDots = leagues.map(([lat, lon]) => toVec(lat, lon));
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  let turn = -START_LON * RADIANS;
  let size = 0;

  function draw(): void {
    if (size === 0) return;
    const scale = size / 280; // Dot sizes are chosen for a 280px globe.
    const r = size * 0.475;
    const c = size / 2;
    const sin = Math.sin(turn);
    const cos = Math.cos(turn);
    const sinT = Math.sin(TILT);
    const cosT = Math.cos(TILT);
    /** Turn, then tilt towards the viewer. z above 0 faces you. */
    const place = ([x, y, z]: Vec): Vec => {
      const x1 = x * cos + z * sin;
      const z1 = z * cos - x * sin;
      return [x1, y * cosT - z1 * sinT, y * sinT + z1 * cosT];
    };
    ctx.clearRect(0, 0, size, size);

    const sea = ctx.createRadialGradient(c - r * 0.35, c - r * 0.45, r * 0.1, c, c, r);
    sea.addColorStop(0, "#6b3fd1");
    sea.addColorStop(0.55, "#3b1d80");
    sea.addColorStop(1, "#1d0d45");
    ctx.fillStyle = sea;
    ctx.beginPath();
    ctx.arc(c, c, r, 0, Math.PI * 2);
    ctx.fill();

    // Land, in three steps of brightness: dimmer near the edge.
    const bands = [new Path2D(), new Path2D(), new Path2D()];
    for (const dot of land) {
      const [x, y, z] = place(dot);
      if (z <= 0.04) continue;
      const radius = (0.9 + z) * scale;
      const px = c + x * r;
      const py = c - y * r;
      const band = bands[z > 0.66 ? 2 : z > 0.33 ? 1 : 0];
      band?.moveTo(px + radius, py);
      band?.arc(px, py, radius, 0, Math.PI * 2);
    }
    ["rgba(205, 190, 255, 0.35)", "rgba(214, 202, 255, 0.65)", "rgba(232, 224, 255, 0.9)"].forEach((colour, i) => {
      const band = bands[i];
      if (!band) return;
      ctx.fillStyle = colour;
      ctx.fill(band);
    });

    for (const host of hosts) {
      const [x, y, z] = place(host.at);
      if (z <= 0.05) continue;
      const px = c + x * r;
      const py = c - y * r;
      const radius = host.size * scale * (0.6 + 0.4 * z);
      ctx.globalAlpha = Math.min(1, z * 3);
      ctx.fillStyle = "rgba(255, 138, 31, 0.28)";
      ctx.beginPath();
      ctx.arc(px, py, radius * 2.1, 0, Math.PI * 2);
      ctx.fill();
      const ball = ctx.createRadialGradient(px - radius * 0.35, py - radius * 0.4, 0, px, py, radius);
      ball.addColorStop(0, "#ffe2c2");
      ball.addColorStop(0.5, "#ff8a1f");
      ball.addColorStop(1, "#c95c00");
      ctx.fillStyle = ball;
      ctx.beginPath();
      ctx.arc(px, py, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    for (const league of leagueDots) {
      const [x, y, z] = place(league);
      if (z <= 0.05) continue;
      ctx.globalAlpha = Math.min(1, z * 3);
      ctx.fillStyle = "#12a5ff"; // Same blue as .key-league in about.css.
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2 * scale;
      ctx.beginPath();
      ctx.arc(c + x * r, c - y * r, 5.5 * scale, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // ---------- Turning ----------

  let frame = 0;
  let last = 0;
  let onScreen = false;
  let dragX: number | null = null;

  function step(now: number): void {
    // After a pause, carry on from where it stopped instead of jumping.
    const seconds = Math.min((now - last) / 1000, 0.1);
    last = now;
    if (dragX === null) turn -= (seconds / TURN_SECONDS) * Math.PI * 2;
    draw();
    frame = requestAnimationFrame(step);
  }
  function update(): void {
    cancelAnimationFrame(frame);
    if (onScreen && !calm.matches) {
      last = performance.now();
      frame = requestAnimationFrame(step);
    } else {
      draw();
    }
  }
  calm.addEventListener("change", update);
  new IntersectionObserver((entries) => {
    onScreen = entries.at(-1)?.isIntersecting ?? false;
    update();
  }).observe(canvas);
  new ResizeObserver(() => {
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    size = canvas.clientWidth;
    canvas.width = Math.round(size * ratio);
    canvas.height = Math.round(size * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    draw();
  }).observe(canvas);

  canvas.addEventListener("pointerdown", (event) => {
    dragX = event.clientX;
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (dragX === null) return;
    turn += (event.clientX - dragX) / (size * 0.475);
    dragX = event.clientX;
    if (calm.matches) draw();
  });
  const drop = (): void => {
    dragX = null;
  };
  canvas.addEventListener("pointerup", drop);
  canvas.addEventListener("pointercancel", drop);

  return canvas;
}
