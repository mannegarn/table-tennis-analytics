// A record in finals, "20 W / 5 L", that opens those finals.

import { el } from "@/lib/dom";
import { finalsUrl } from "@/lib/links";

export function finalsLink(playerSk: string, record: string): HTMLElement {
  return el("a", {
    className: "finals-link",
    text: record,
    attrs: { href: finalsUrl(playerSk), title: "See these finals", "aria-label": `${record}, see these finals` },
  });
}
