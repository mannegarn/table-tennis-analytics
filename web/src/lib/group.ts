/**
 * Items with the same key together. The groups come in the order of their first item, and each keeps the
 * order of the items.
 *
 * Our own, because Map.groupBy() is missing in browsers that the build still supports (before Safari 17.4).
 */
export function groupBy<T, K>(items: Iterable<T>, keyOf: (item: T) => K): Map<K, T[]> {
  const groups = new Map<K, T[]>();
  for (const item of items) {
    const key = keyOf(item);
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  return groups;
}
