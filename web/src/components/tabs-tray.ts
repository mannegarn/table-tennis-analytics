// The drop-downs of the top bar: a tray with small tabs for each group, below its button.
//
// The page you are on shows the tray of its own group, which scrolls away with the page. A click on a
// button opens the tray of that group, over the page if there is no room for it. Nothing else changes
// until you pick a link.
//
// CSS cannot know where a button is. The build writes hangTrays() into the page as text, right after
// the trays (shell-html.ts), so they are in their place at the first moment, before the code of the page
// arrives. So it uses nothing from outside itself, and only runs in the browser.
// How the trays look and open: shell.css.

export function hangTrays(): void {
  const room = document.querySelector<HTMLElement>(".subnav");
  const bar = document.querySelector<HTMLElement>(".topbar");
  const fan = bar?.querySelector<SVGElement>(".tray-fan");
  if (!room || !bar || !fan) return;
  const buttons = [...bar.querySelectorAll<HTMLElement>("[aria-controls]")];
  const trayOf = (button: HTMLElement) => document.getElementById(button.getAttribute("aria-controls") ?? "");
  /** The group of this page. About and Head to head have none. */
  const home = buttons.find((button) => button.hasAttribute("aria-current"));
  let shown = home;
  let openedAt = 0;

  /** The tray under its button, and the fan from the sides of the button to the edge of the tray. */
  const place = (): void => {
    const tray = shown && trayOf(shown);
    if (!shown || !tray) return;
    // While it is pressed it is drawn smaller (base.css), around the same middle. This is its real size.
    const { offsetWidth: buttonWidth, offsetHeight: buttonHeight } = shown;
    const drawn = shown.getBoundingClientRect();
    const buttonLeft = drawn.left + (drawn.width - buttonWidth) / 2;
    const { paddingLeft, paddingRight } = getComputedStyle(room);
    const start = room.getBoundingClientRect().left + Number.parseFloat(paddingLeft);
    const space = room.clientWidth - Number.parseFloat(paddingLeft) - Number.parseFloat(paddingRight);
    // Its middle under the button, as far as the sides of the page allow.
    const middle = buttonLeft + buttonWidth / 2 - tray.offsetWidth / 2 - start;
    const from = Math.max(0, Math.min(middle, space - tray.offsetWidth));

    // The fan ends on the flat part of the edge. The squircle bends so slowly that part of it counts too.
    const { borderTopLeftRadius, top } = getComputedStyle(tray);
    const radius = Math.min(Number.parseFloat(borderTopLeftRadius), tray.offsetHeight / 2);
    const corner = radius * (CSS.supports("corner-shape", "squircle") ? 0.7 : 1);
    const flare = (side: number): number => Math.max(0, Math.min(28, side - corner));
    const left = flare(buttonLeft - start - from);
    const right = flare(start + from + tray.offsetWidth - buttonLeft - buttonWidth);
    const width = left + buttonWidth + right;
    // From the middle of the button, where its sides are straight, to the tray.
    const inBar = Math.ceil(bar.getBoundingClientRect().bottom - drawn.top - drawn.height / 2);
    const height = inBar + Number.parseFloat(top);

    const sizes = {
      "--tray-from": from,
      "--fan-from": buttonLeft - left,
      "--fan-in-tray": buttonLeft - left - start - from,
      "--fan-w": width,
      "--fan-h": inBar,
    };
    for (const [name, size] of Object.entries(sizes)) {
      document.documentElement.style.setProperty(name, `${size.toFixed(1)}px`);
    }
    // Straight down first, then a curve like that of the corners: it bends slowly at both ends.
    const bend = height - 28;
    const leftLine = `M${left} 0V${bend}C${left} ${bend + 20} ${left * 0.7} ${height} 0 ${height}`;
    const side = width - right;
    const rightLine = `C${side + right * 0.3} ${height} ${side} ${bend + 20} ${side} ${bend}V0`;
    const [fill, line] = fan.querySelectorAll("path");
    fill?.setAttribute("d", `${leftLine}H${width}${rightLine}Z`);
    line?.setAttribute("d", `${leftLine}M${width} ${height}${rightLine}`);
    // The colours go by height: the line fades in beside the button, and below the bar the fill has
    // the colour of the tray, up to its edge (0.75px above the end, see .tray-fan).
    for (const gradient of fan.querySelectorAll("linearGradient")) gradient.setAttribute("y2", String(height));
    const ends = [0, buttonHeight / 2, inBar - 1.75, inBar - 1.75, height - 0.75, height - 0.75];
    for (const [index, end] of ends.entries()) {
      fan.querySelectorAll("#tray-fan-fill stop")[index]?.setAttribute("offset", (end / height).toFixed(3));
    }
    fan.querySelector("#tray-fan-line stop:last-child")?.setAttribute("offset", (buttonHeight / 2 / height).toFixed(3));
  };

  /** How far the tray is under the bar. */
  const under = (): number => bar.getBoundingClientRect().bottom - room.getBoundingClientRect().top;
  // The bar stays on the screen and the tray scrolls away under it. Then the fan would point at nothing.
  const fade = (): void => {
    fan.style.opacity = shown ? String(Math.max(0, Math.min(1, 1 - under() / 24))) : "0";
  };

  /** isOpen: by a click, so it stays below the bar, over the page. */
  const show = (button: HTMLElement | undefined, isOpen: boolean): void => {
    shown = button;
    openedAt = scrollY;
    for (const each of buttons) {
      each.setAttribute("aria-expanded", String(each === button));
      trayOf(each)?.toggleAttribute("hidden", each !== button);
    }
    room.classList.toggle("is-open", isOpen);
    room.classList.remove("opens");
    place();
    fade();
    if (!isOpen) return;
    void room.offsetWidth; // So the animation starts again.
    room.classList.add("opens");
  };
  const isOpen = (): boolean => room.classList.contains("is-open");
  const close = (): void => {
    if (isOpen()) show(home, false);
  };

  for (const button of buttons) {
    button.addEventListener("click", (event) => {
      if (isOpen() && shown === button) {
        close();
        return;
      }
      if (shown !== button || under() > 1) show(button, true);
      // With the keyboard: on to the links, as they come later in the page than the rest of the bar.
      if (event.detail === 0) trayOf(button)?.querySelector("a")?.focus();
    });
  }
  document.addEventListener("pointerdown", ({ target }) => {
    if (target instanceof Element && !target.closest(".subnav-tray, .topnav [aria-controls]")) close();
  });
  document.addEventListener("keydown", ({ key }) => {
    if (key !== "Escape" || !isOpen()) return;
    const button = shown;
    const inTray = room.contains(document.activeElement);
    close();
    if (inTray) button?.focus();
  });
  addEventListener(
    "scroll",
    () => {
      if (Math.abs(scrollY - openedAt) > 40) close();
      fade();
    },
    { passive: true },
  );
  // Back can bring the page as it was left, with the tray open.
  addEventListener("pageshow", ({ persisted }) => {
    if (persisted) close();
  });

  show(home, false);
  new ResizeObserver(place).observe(bar);
  bar.querySelector(".topnav-main")?.addEventListener("scroll", place, { passive: true });
  void document.fonts.ready.then(place);

  // On the first page of a visit it drops open. From page to page it just stays.
  if (document.referrer && new URL(document.referrer).origin === location.origin) return;
  const open = (): void => room.classList.add("opens");
  // A page that Chrome opened in the background, before the click, waits until you see it.
  if ((document as { prerendering?: boolean }).prerendering) {
    document.addEventListener("prerenderingchange", open, { once: true });
  } else {
    open();
  }
}
