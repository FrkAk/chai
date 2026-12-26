import { useState, type ComponentType } from "react";
import { queryOptions, useQuery } from "@tanstack/react-query";
import { queryClient } from "../../query/query";
import { navigate } from "../../shell/router";
import { Sheet } from "../../ui/Sheet";
import { Trouble, Waiting } from "../../ui/Trouble";
import type { Application } from "../applications/data";
import { lookAt } from "./where";

/** Try again goes away. A dialog returns to its opener, a sheet to its tab. */
export function focusBeforeRetry(button: Element, opener?: Element | null) {
  const panel = button.closest('[role="tabpanel"]');
  if (
    opener instanceof HTMLElement &&
    (panel ?? button.closest(".desk-task"))?.contains(opener) &&
    opener.checkVisibility()
  )
    opener.focus();
  else if (panel)
    document.getElementById(panel.getAttribute("aria-labelledby")!)?.focus();
}

/**
 * Load a sheet independently, when it is first drawn or before that with `load`. A missing
 * script must not replace the rest of the desk.
 */
export function sheet<Props extends object>(
  title: string,
  load: () => Promise<{ default: ComponentType<Props> }>,
) {
  const code = queryOptions({
    queryKey: ["desk-sheet", title],
    queryFn: load,
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
    networkMode: "always",
  });
  /** Retry here without reloading the application or losing what was typed. */
  function Open(props: Props & { loadingTitle?: string }) {
    const [opener] = useState(() => document.activeElement);
    const read = useQuery(code);
    const Part = read.data?.default;
    if (Part) return <Part {...props} />;
    return (
      <Sheet title={props.loadingTitle ?? title}>
        {read.error ? (
          <Trouble
            title="Chai could not open this sheet"
            onRetry={({ currentTarget }) => {
              focusBeforeRetry(currentTarget, opener);
              void read.refetch();
            }}
            trying={read.isFetching}
          >
            Your work is still here.
          </Trouble>
        ) : (
          <Waiting>Opening it</Waiting>
        )}
      </Sheet>
    );
  }
  // One that fails is loaded again when it is drawn, and says so there.
  return Object.assign(Open, { load: () => queryClient.prefetchQuery(code) });
}

export const Permission = sheet(
  "Let chai put the CV together",
  () => import("./Permission"),
);
/**
 * Let chai put a CV together, on a desk that may have a new one already: that
 * is decided on first, because another start would throw it away.
 */
export function useByChai(app: Application) {
  const [asking, setAsking] = useState(false);
  return {
    ask: () =>
      app.cv_writing === "review"
        ? navigate(lookAt(app.id, "writing"))
        : setAsking(true),
    asked: asking && <Permission app={app} onClose={() => setAsking(false)} />,
  };
}
export const Versions = sheet("Versions", () => import("./Versions"));
export const PaperSheet = sheet("Paper", () => import("./PaperSheet"));
