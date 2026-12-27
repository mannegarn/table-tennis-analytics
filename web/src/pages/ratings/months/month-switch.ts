// Going from one month to another. Someone who steps quickly asks for the next month while
// the one before is still on its way, so only the answer to the last question counts.

interface SwitchEvents<T> {
  /** Asked for a month, or for today (null). It may still be on its way. */
  onAsk: (month: string | null) => void;
  /** It is here. Null is today, which never has to be downloaded. */
  onShow: (file: T | null) => void;
  /** It did not come. The lists still show what they did, which is shown again as the choice. */
  onFail: (error: unknown, failed: string, shown: string | null) => void;
}

/** shown is what the page starts with. Returns a function that asks for a month, or for today. */
export function monthSwitch<T>(
  shown: string | null,
  load: (month: string) => Promise<T>,
  { onAsk, onShow, onFail }: SwitchEvents<T>,
): (month: string | null) => Promise<void> {
  let request = 0;
  return async (month) => {
    const mine = ++request;
    onAsk(month);
    let file: T | null = null;
    try {
      if (month !== null) file = await load(month);
    } catch (error) {
      if (mine === request && month !== null) onFail(error, month, shown);
      return;
    }
    if (mine !== request) return; // Another month was asked for meanwhile.
    shown = month;
    onShow(file);
  };
}
