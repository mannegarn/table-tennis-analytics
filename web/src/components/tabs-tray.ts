// The drop-downs of the top bar: a tray with small tabs for each group, below its button.
//
// The page you are on shows the tray of its own group, which scrolls away with the page. A click on a
// button opens its tray, and a second click closes it. The page never moves: it always keeps the room for
// its own tray, and every other one opens over it. When another tray closes, that of the page comes back,
// unless you closed that one too. Nothing else changes until you pick a link.
//
// One gray line goes from one side of the button round the tray to the other side. It is one path, worked
// out again for each frame, so its parts always meet. It is drawn twice, from the same numbers: in the bar
// (.tray-neck) and below it (.tray-edge). The bar stays while the tray scrolls, so one drawing cannot do both.
//
// CSS cannot know where a button is. The build writes hangTrays() into the page as text, right after
// the trays (shell-html.ts), so they are in their place at the first moment, before the code of the page
// arrives. So it uses nothing from outside itself, and only runs in the browser.
// How the trays look: shell.css.

export function hangTrays(): void {
  const room = document.querySelector<HTMLElement>(".subnav");
  const bar = document.querySelector<HTMLElement>(".topbar");
  const neck = bar?.querySelector<SVGElement>(".tray-neck");
  const edge = room?.querySelector<SVGElement>(".tray-edge");
  if (!room || !bar || !neck || !edge) return;
  const paths = [...neck.querySelectorAll("path"), ...edge.querySelectorAll("path")];
  const buttons = [...bar.querySelectorAll<HTMLElement>("[aria-controls]")];
  const trayOf = (button: HTMLElement) => document.getElementById(button.getAttribute("aria-controls") ?? "");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const within = (n: number): number => Math.max(0, Math.min(1, n));

  /** The outline. x: from the left of the window. y: from the top of the bar. */
  interface Shape {
    /** The sides of the button. */
    from: number;
    to: number;
    /** The middle of the button, where its sides are straight: the line starts here. */
    start: number;
    /** The tray. */
    left: number;
    right: number;
    top: number;
    bottom: number;
  }
  const PARTS = ["from", "to", "start", "left", "right", "top", "bottom"] as const;

  /** The group of this page. About and Head to head have none. */
  const home = buttons.find((button) => button.hasAttribute("aria-current"));
  /** The tray that comes back when another one closes. None once you have closed it. */
  let own = home;
  let shown: HTMLElement | undefined;
  /** What is drawn now. None when no tray shows. */
  let drawn: Shape | undefined;
  let openedAt = 0;
  /** The running animation: where it goes, and its next frame. */
  let goal: Shape | undefined;
  let frame = 0;

  // ---------- Where it is ----------

  /** Puts a tray below its button, and gives the outline round both. */
  const shapeOf = (button: HTMLElement): Shape => {
    const tray = trayOf(button) as HTMLElement;
    const barBox = bar.getBoundingClientRect();
    const roomBox = room.getBoundingClientRect();
    // While it is pressed it is drawn smaller (base.css), around the same middle. This is its real size.
    const box = button.getBoundingClientRect();
    const middle = box.left + box.width / 2;
    const start = box.top + box.height / 2 - barBox.top;
    const { width, height } = tray.getBoundingClientRect();
    // Its middle under that of the button, as far as the sides of the page allow.
    const side = Number.parseFloat(getComputedStyle(room).paddingLeft);
    const left = Math.max(roomBox.left + side, Math.min(middle - width / 2, roomBox.right - side - width));
    const top = barBox.height + tray.offsetTop;
    tray.style.left = `${left - roomBox.left}px`;
    edge.style.left = `${-roomBox.left}px`; // So both drawings start at the left of the window.
    edge.querySelector("g")?.setAttribute("transform", `translate(0 ${-barBox.height})`);
    // In the bar, the line fades in beside the button, and the fill between the button and the tray.
    const bottom = start + button.offsetHeight / 2;
    for (const [index, ends] of [
      [bottom, barBox.height],
      [start, bottom],
    ].entries()) {
      const gradient = neck.querySelectorAll("linearGradient")[index];
      gradient?.setAttribute("y1", String(ends[0]));
      gradient?.setAttribute("y2", String(ends[1]));
    }
    return {
      from: middle - button.offsetWidth / 2,
      to: middle + button.offsetWidth / 2,
      start,
      left,
      right: left + width,
      top,
      bottom: top + height,
    };
  };

  /** Rolled up behind the button. */
  const folded = (shape: Shape, button: HTMLElement): Shape => ({
    ...shape,
    left: shape.from,
    right: shape.to,
    top: shape.start,
    bottom: shape.start + button.offsetHeight / 2,
  });

  /** How far the room of the page's tray is under the bar. */
  const under = (): number => {
    const isOpen = room.classList.contains("is-open"); // Then it stays below the bar, wherever the page is.
    room.classList.remove("is-open");
    const px = bar.getBoundingClientRect().bottom - room.getBoundingClientRect().top;
    room.classList.toggle("is-open", isOpen);
    return px;
  };

  // ---------- Drawing it ----------

  // The corners of the site (--corner): "superellipse(1.7)", or nothing in a browser that only knows
  // circles, which are 1. x^n + y^n = 1, with n = 2 for a circle.
  const look = getComputedStyle(trayOf(buttons[0] as HTMLElement) as HTMLElement);
  const bend = Number.parseFloat(/[\d.]+/.exec(look.getPropertyValue("corner-top-left-shape"))?.[0] ?? "1");
  const power = 2 / 2 ** bend;
  const roundest = Number.parseFloat(look.borderTopLeftRadius);
  /** How far a corner is along its two directions: it starts in the second one. */
  const STEPS = Array.from({ length: 16 }, (_, i) => {
    const angle = ((i + 1) / 16) * (Math.PI / 2);
    return [1 - Math.max(0, Math.cos(angle)) ** power, Math.sin(angle) ** power] as const;
  });
  /** A corner from one point to another. It starts up or down, or to the side. */
  const corner = (x0: number, y0: number, x1: number, y1: number, upright: boolean): string =>
    `L${x0.toFixed(2)} ${y0.toFixed(2)}${STEPS.map(([slow, fast]) => {
      const x = x0 + (x1 - x0) * (upright ? slow : fast);
      const y = y0 + (y1 - y0) * (upright ? fast : slow);
      return `L${x.toFixed(2)} ${y.toFixed(2)}`;
    }).join("")}`;

  const outline = ({ from, to, start, ...tray }: Shape): string => {
    // The line is 1.5px wide, and all of it is on the tray.
    const [left, right, top, bottom] = [tray.left + 0.75, tray.right - 0.75, tray.top + 0.75, tray.bottom - 0.75];
    /** The curve from the button into the edge and the corners of the tray, on one side. gap: from the button to the tray's side. */
    const sideOf = (gap: number) => {
      // Before the tray gets wider than the button, its side is one line up to the middle of the button.
      const edgeTop = start + (top - start) * within(gap / 24);
      const round = Math.max(0, Math.min(roundest, (bottom - edgeTop) / 2, (right - left) / 2));
      const flare = Math.max(0, Math.min(round, edgeTop - start));
      // Both get narrower if there is no room beside the button.
      return { edgeTop, round, flare, share: within(gap / (flare + round || 1)) };
    };
    const [l, r] = [sideOf(from - left), sideOf(right - to)];
    return [
      `M${from.toFixed(2)} ${start.toFixed(2)}`,
      corner(from, l.edgeTop - l.flare, from - l.flare * l.share, l.edgeTop, true),
      corner(left + l.round * l.share, l.edgeTop, left, l.edgeTop + l.round, false),
      corner(left, bottom - l.round, left + l.round, bottom, true),
      corner(right - r.round, bottom, right, bottom - r.round, false),
      corner(right, r.edgeTop + r.round, right - r.round * r.share, r.edgeTop, true),
      corner(to + r.flare * r.share, r.edgeTop, to, r.edgeTop - r.flare, false),
      `L${to.toFixed(2)} ${start.toFixed(2)}`,
    ].join("");
  };

  const draw = (shape: Shape | undefined): void => {
    drawn = shape;
    const line = shape ? outline(shape) : "";
    for (const path of paths) path.setAttribute("d", line);
    if (!shape) return;
    // The words show only inside the outline.
    const below = bar.getBoundingClientRect().height - room.getBoundingClientRect().top;
    for (const button of buttons) {
      const tray = trayOf(button);
      if (!tray || tray.hidden) continue;
      const box = tray.getBoundingClientRect(); // Not offsetLeft and so on: they round.
      const cut = [
        shape.top - box.top - below,
        box.right - shape.right,
        box.bottom + below - shape.bottom,
        shape.left - box.left,
      ];
      const inset = cut.map((px) => `${Math.max(0, px)}px`).join(" ");
      tray.style.clipPath = cut.some((px) => px > 0.1) ? `inset(${inset})` : "";
    }
  };

  // The bar stays on the screen and the tray of the page scrolls away under it. Then the neck would point at nothing.
  const fade = (): void => {
    neck.style.opacity = room.classList.contains("is-open") ? "1" : String(within(1 - under() / 24));
  };

  // ---------- Moving it ----------

  const slowDown = (p: number): number => 1 - (1 - within(p)) ** 3;
  /** Opening: first down, then to the sides. */
  const opening = (part: keyof Shape, p: number): number => {
    if (part === "top") return slowDown(p * 2);
    if (part === "left" || part === "right") return slowDown((p - 0.2) / 0.8);
    return slowDown(p);
  };
  /** How each way to move goes, and how long it takes. */
  const MOVES = {
    open: { ms: 340, at: opening },
    // The same way back.
    close: { ms: 220, at: (part: keyof Shape, p: number) => 1 - opening(part, (1 - p) ** 2) },
    /** From one button to another. */
    slide: { ms: 280, at: (_: keyof Shape, p: number) => slowDown(p) },
  };

  const move = (to: Shape, way: keyof typeof MOVES, done: () => void): void => {
    cancelAnimationFrame(frame);
    goal = to;
    const start = drawn ?? to;
    const words = buttons.map((button) => {
      const tray = trayOf(button) as HTMLElement;
      return { tray, before: Number(tray.style.opacity || 1), after: button === shown ? 1 : 0 };
    });
    const { ms, at } = MOVES[way];
    let began: number | undefined;
    const step = (now: number): void => {
      began ??= now;
      const p = calm.matches ? 1 : within((now - began) / ms);
      const end = goal ?? to; // The bar can get another size on the way.
      draw(
        Object.fromEntries(
          PARTS.map((part) => [part, start[part] + (end[part] - start[part]) * at(part, p)]),
        ) as unknown as Shape,
      );
      for (const { tray, before, after } of words) {
        // Away at once, and in once there is room.
        tray.style.opacity = String(before + (after - before) * within(after ? (p - 0.35) / 0.45 : p / 0.35));
      }
      if (p < 1) {
        frame = requestAnimationFrame(step);
        return;
      }
      goal = undefined;
      for (const { tray, after } of words) tray.hidden = !after;
      done();
    };
    step(performance.now());
  };

  /** isOver: over the page, below the bar wherever the page is. If not, it is in its room in the page. */
  const show = (button: HTMLElement | undefined, isOver: boolean, way?: keyof typeof MOVES): void => {
    cancelAnimationFrame(frame);
    goal = undefined;
    shown = button;
    openedAt = scrollY;
    room.classList.toggle("is-open", isOver);
    for (const each of buttons) each.setAttribute("aria-expanded", String(each === button));
    const tray = button && trayOf(button);
    if (tray?.hidden) {
      tray.hidden = false;
      tray.style.opacity = "0";
    }
    fade();
    if (button && way) {
      const shape = shapeOf(button);
      if (way === "open") {
        drawn = folded(shape, button);
        for (const each of buttons) {
          const other = trayOf(each) as HTMLElement;
          other.hidden = each !== button;
          other.style.opacity = "0";
        }
      }
      move(shape, way, () => undefined);
      return;
    }
    for (const each of buttons) {
      const other = trayOf(each) as HTMLElement;
      other.hidden = each !== button;
      other.style.opacity = each === button ? "1" : "0";
    }
    draw(button && shapeOf(button));
  };

  const open = (button: HTMLElement): void => {
    const atTop = under() <= 1;
    // The tray of the page has scrolled away: nothing to slide from.
    const isGone = !atTop && !room.classList.contains("is-open");
    if (button === home && atTop) own = home;
    show(button, button !== home || !atTop, !drawn || isGone ? "open" : "slide");
  };

  /** Back to the tray of the page, or behind the button. */
  const close = (): void => {
    const button = shown;
    if (!button) return;
    const atTop = under() <= 1;
    if (own && atTop) {
      show(own, false, "slide");
      return;
    }
    shown = undefined;
    button.setAttribute("aria-expanded", "false");
    move(folded(shapeOf(button), button), "close", () => show(own, false));
  };
  const isOver = (): boolean => shown !== undefined && room.classList.contains("is-open");

  for (const button of buttons) {
    button.addEventListener("click", (event) => {
      const isInRoom = under() <= 1;
      if (shown === button && (isOver() || isInRoom)) {
        if (button === own && isInRoom) own = undefined;
        close();
        return;
      }
      open(button);
      // With the keyboard: on to the links, as they come later in the page than the rest of the bar.
      if (event.detail === 0) trayOf(button)?.querySelector("a")?.focus();
    });
  }
  document.addEventListener("pointerdown", ({ target }) => {
    if (isOver() && target instanceof Element && !target.closest(".subnav-tray, .topnav [aria-controls]")) close();
  });
  document.addEventListener("keydown", ({ key }) => {
    if (key !== "Escape" || !isOver()) return;
    const button = shown;
    const inTray = room.contains(document.activeElement);
    close();
    if (inTray) button?.focus();
  });
  addEventListener(
    "scroll",
    () => {
      if (isOver() && Math.abs(scrollY - openedAt) > 40) close();
      fade();
    },
    { passive: true },
  );
  // Back can bring the page as it was left, with the tray open.
  addEventListener("pageshow", ({ persisted }) => {
    if (persisted && isOver()) show(own, false);
  });

  /** The bar has another size, or its buttons another place. */
  const place = (): void => {
    if (!shown) return;
    const shape = shapeOf(shown);
    if (goal) goal = shape;
    else draw(shape);
  };
  show(home, false);
  new ResizeObserver(place).observe(bar);
  bar.querySelector(".topnav-main")?.addEventListener("scroll", place, { passive: true });
  void document.fonts.ready.then(place);

  // On the first page of a visit it drops open. From page to page it just stays.
  if (!home || (document.referrer && new URL(document.referrer).origin === location.origin)) return;
  const drop = (): void => show(home, false, "open");
  // A page that Chrome opened in the background, before the click, waits until you see it.
  if ((document as { prerendering?: boolean }).prerendering) {
    document.addEventListener("prerenderingchange", drop, { once: true });
  } else {
    drop();
  }
}
