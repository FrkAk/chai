import type { ReactNode } from "react";
import { PickOne } from "../../ui/Choice";
import { formatNumber, plural } from "../../ui/format";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useStats, type Period } from "./data";
import { pace } from "./list";

export const PERIODS: { value: Period; label: string }[] = [
  { value: "90d", label: "90 days" },
  { value: "12m", label: "12 months" },
  { value: "all", label: "All time" },
];

type Stats = NonNullable<ReturnType<typeof useStats>["data"]>;
const bold = (count: number, one: string) => (
  <strong>{plural(count, one)}</strong>
);

/** What the server calls jobs without a source, as it reads in the sentence. */
const THROUGH: Record<string, string> = {
  "Added by hand": "for jobs added one by one",
  "Removed source": "through sources you deleted",
};

/** What came of the applications sent, in two or three sentences. */
function Told({ stats, period }: { stats: Stats; period: Period }) {
  const { applied, replied, interviews } = stats;
  const offers = Number(
    stats.funnel.find(({ stage }) => stage === "offer")?.count ?? 0,
  );
  if (!applied)
    return (
      <p>
        {period === "all"
          ? "You have not sent an application yet."
          : "You sent nothing in this time."}
      </p>
    );
  const led: ReactNode[] = [
    interviews > 0 && bold(interviews, "interview"),
    offers > 0 && bold(offers, "offer"),
  ].filter(Boolean);
  const sources = (stats.by_source ?? []).map((row) => ({
    source: String(row.source),
    applied: Number(row.applied),
    replied: Number(row.replied),
  }));
  const known = sources.reduce((sum, row) => sum + row.applied, 0);
  return (
    <>
      <p className="told">
        You sent {bold(applied, "application")}.{" "}
        {replied ? (
          <>
            <strong>
              {applied === 1 ? "It" : `${formatNumber(replied)} of them`} got an
              answer
            </strong>
            {pace(replied, stats.median_days_to_reply)}.
          </>
        ) : (
          "Nobody answered yet."
        )}
        {led.length > 0 && (
          <>
            {" "}
            That led to {led[0]}
            {led.length > 1 && <> and {led[1]}</>}.
          </>
        )}
      </p>
      <p className="ch-soft">
        {sources.map(
          (row) =>
            `Of ${row.applied} ${THROUGH[row.source] ?? `sent through ${row.source}`}, ${row.replied || "none"} ${row.replied === 1 ? "was" : "were"} answered. `,
        )}
        {known < applied &&
          (known
            ? "Other sources have fewer than 5, too few to tell."
            : "Chai compares your sources once 5 were sent through one of them.")}
      </p>
    </>
  );
}

/** How it is going: a short text at the end of the list, no charts. */
export function Going({
  period,
  onPeriod,
}: {
  period: Period;
  onPeriod: (period: Period) => void;
}) {
  const stats = useStats(period);
  return (
    <section className="going" aria-labelledby="going">
      <div className="ch-row wrap">
        <h2 className="ch-sign" id="going">
          How it is going
        </h2>
        <PickOne
          label="Period"
          options={PERIODS}
          value={period}
          onChange={onPeriod}
        />
      </div>
      {stats.data ? (
        <Told stats={stats.data} period={period} />
      ) : stats.isError ? (
        <Trouble
          title="Could not count your applications"
          onRetry={() => void stats.refetch()}
          trying={stats.isFetching}
        >
          The list above is up to date. Nothing is lost.
        </Trouble>
      ) : (
        <Waiting>Counting your applications</Waiting>
      )}
    </section>
  );
}
