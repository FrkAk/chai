import type { Checks } from "../../shell/needs";
import { againLine } from "./again";

/** Above the list: which answers are from before a change, and when that ends. */
export default function CheckedAgain({ checks }: { checks: Checks }) {
  const { hold, says } = againLine(checks);
  return (
    <div className="ch-row wrap intro">
      <span className="grow">{says}</span>
      {hold && (
        <a className="ch-link" href={hold.to}>
          {hold.act}
        </a>
      )}
    </div>
  );
}
