import { useLastMatching } from "../../query/shell";
import { href } from "../../shell/router";

/** The same destination from Street, a source or a search. */
export function StartLink({ className }: { className: string }) {
  return (
    <a className={className} href={href("setup", {}, { step: "done" })}>
      Go to Start
    </a>
  );
}

/** The owner's way back to Start, wherever a visit would otherwise be promised. */
export function useStartNotice() {
  return useLastMatching()?.before_start ? (
    <span>
      Chai waits for you to start looking. <StartLink className="ch-link" />
    </span>
  ) : null;
}
