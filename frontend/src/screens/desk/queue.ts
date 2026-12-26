// Which application comes next, and which version of a paper counts. No React:
// tests/desk.test.mjs runs it directly.

/** Where an application stands among those that are ready to send. */
export function queuePlace<T extends { id: string }>(queue: T[], id: string) {
  const index = queue.findIndex((item) => item.id === id);
  if (index < 0) return null;
  return {
    position: index + 1,
    total: queue.length,
    previous: queue[index - 1] ?? null,
    next: queue[index + 1] ?? null,
  };
}

/**
 * The ready application to open after `id` was stamped as sent: the next one in
 * the queue, else the first other one; null when it was the last.
 */
export function nextReady<T extends { id: string }>(queue: T[], id: string) {
  const index = queue.findIndex((item) => item.id === id);
  const others = queue.filter((item) => item.id !== id);
  if (!others.length) return null;
  return index < 0 ? others[0] : (queue[index + 1] ?? others[0]);
}

/** The current revisions: those no later revision replaces. */
export function currentOf<
  T extends { id: string; kind: string; created_at: string },
>(revisions: (T & { previous_id?: string | null })[], kind: string) {
  const replaced = new Set(revisions.map((item) => item.previous_id));
  return (
    revisions
      .filter((item) => item.kind === kind && !replaced.has(item.id))
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null
  );
}

/**
 * Every version of a kind, the one in use first and then the newest. The last
 * one added need not be in use: an older one can have replaced it.
 */
export function versionsOf<
  T extends { id: string; kind: string; created_at: string },
>(revisions: (T & { previous_id?: string | null })[], kind: string) {
  const used = currentOf(revisions, kind);
  const others = revisions.filter(
    (item) => item.kind === kind && item !== used,
  );
  return used ? [used, ...others] : others;
}
