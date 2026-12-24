import type { Schema } from "../../api/client";
import { inert } from "../../ui/format";
import { capMarks, checkedBy, pointsLine, type checksOf } from "./summary";

/** The name above the opinions on this page, only when there are some. */
export function Checks({ by, mixed }: ReturnType<typeof checksOf>) {
  return by ? (
    <p className="ch-soft any byline">
      Checked by <bdi>{by}</bdi>
      {mixed && " unless noted"}.
    </p>
  ) : null;
}

/** The start of a reason with how many points are met. A different name goes with its own reason. */
export function Reason({
  verdict,
  by,
}: {
  verdict: Schema<"Fit"> & Parameters<typeof pointsLine>[0];
  by: string;
}) {
  const name = checkedBy(verdict);
  return (
    <>
      <bdi className="ch-why">{capMarks(inert(verdict.reason))}</bdi>
      {pointsLine(verdict)}
      {name !== by && (
        <>
          {" "}
          (<bdi>{name}</bdi>)
        </>
      )}
    </>
  );
}
