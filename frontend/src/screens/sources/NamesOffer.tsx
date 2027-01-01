import { NAMES } from "../../shell/limit";
import { href } from "../../shell/router";
import { plural } from "../../ui/format";
import { useProposal } from "./proposal";

/**
 * Where the names of the person's work stand: an AI looks for them now, or
 * its proposals wait. Nothing while there is nothing to go on with.
 */
export function NamesOffer({ setup }: { setup?: boolean }) {
  const { data } = useProposal();
  const running = data?.state === "running";
  if (setup && data?.state === "ready" && !data.outdated) return null;
  const waiting = data?.searches.length ?? 0;
  if (!running && !waiting) return null;
  return (
    <p>
      {running
        ? `${NAMES[data!.provider]} is looking for names of your work.`
        : `${plural(waiting, "proposed search waits", "proposed searches wait")} for you.`}{" "}
      <a
        className="ch-link"
        href={href("names", {}, setup ? { from: "setup" } : {})}
      >
        {running ? "See how far it is" : "Choose"}
      </a>
    </p>
  );
}
