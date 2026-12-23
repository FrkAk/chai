import { useEffect, useState } from "react";
import { dayOf } from "./format";

/** Local midnight for a screen whose dates change even when its data does not. */
export function useLocalDay() {
  const [day, setDay] = useState(() => dayOf(Date.now()).getTime());
  useEffect(() => {
    let timer: number;
    /** Recalculate on return, including after a time zone or clock change. */
    function schedule() {
      clearTimeout(timer);
      if (document.hidden) return;
      const now = new Date();
      setDay(dayOf(now).getTime());
      const midnight = new Date(now).setHours(24, 0, 0, 0);
      timer = window.setTimeout(schedule, midnight - now.getTime());
    }
    schedule();
    document.addEventListener("visibilitychange", schedule);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, []);
  return day;
}
