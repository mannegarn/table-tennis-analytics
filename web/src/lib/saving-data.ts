/** The browser asks for fewer downloads, as on a small data plan. Then nothing is loaded ahead. */
export function savingData(): boolean {
  return (navigator as { connection?: { saveData?: boolean } }).connection?.saveData === true;
}
