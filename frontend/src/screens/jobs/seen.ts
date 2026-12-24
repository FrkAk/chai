// The new jobs opened in this browser, for the unread dot of a row. A
// convenience kept in localStorage: without it every new job reads unread.
import { useCallback, useState } from "react";

const KEY = "chai-jobs-seen";
const KEEP = 3000;

function load(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(value)
      ? value.filter((id) => typeof id === "string")
      : [];
  } catch {
    return [];
  }
}

/** Which jobs were opened, and how to mark some as read or not read. */
export function useSeen() {
  const [seen, setSeen] = useState<ReadonlySet<string>>(() => new Set(load()));
  const mark = useCallback((ids: string[], read = true) => {
    setSeen((current) => {
      if (ids.every((id) => current.has(id) === read)) return current;
      const others = [...current].filter((id) => !ids.includes(id));
      const next = (read ? [...others, ...ids] : others).slice(-KEEP);
      try {
        localStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        // Private windows and blocked storage: the dot stays this session.
      }
      return new Set(next);
    });
  }, []);
  return { seen, mark };
}
