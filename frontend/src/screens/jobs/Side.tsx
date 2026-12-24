import { Suspense, lazy, type ReactNode, type RefObject } from "react";
import { usePreferences } from "../../query/preferences";
import { href } from "../../shell/router";
import { formatNumber, plural } from "../../ui/format";
import { Button, CloseButton, TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { Field, Input } from "../../ui/Field";
import { Over } from "../../ui/Over";
import { Sheet } from "../../ui/Sheet";
import { Waiting } from "../../ui/Trouble";
import { useVisits } from "./data";
import { NO_INTERNET, inSentences, nextCheck, triesAgain } from "./model";
import type { Find } from "./useFind";

const Filters = lazy(() => import("./Filters"));
/** The fields to filter by, once they are here. */
const Fields = ({ find }: { find: Find }) => (
  <Suspense fallback={<Waiting>Opening the filters</Waiting>}>
    <Filters find={find} />
  </Suspense>
);

/** What is not read yet, in the place of a count. */
const UNREAD = "…";

/** How many sources there are, and when they are checked next. */
function sourcesLine({
  data,
  isError,
  start,
  retry,
}: ReturnType<typeof useVisits>) {
  if (isError) return "Could not read your sources.";
  if (!data) return UNREAD;
  if (!data.source_count) return "No sources yet.";
  if (data.enabled_sources && start) return start;
  return `${plural(data.source_count, "source")}. ${
    retry
      ? `${NO_INTERNET}. ${triesAgain(retry)}`
      : data.next_run_at
        ? `Next check ${nextCheck(data.next_run_at)}.`
        : "No check is planned."
  }`;
}

/** How many jobs were put aside, and how many of them by the person. */
function asideLine(counts: Find["dismissed"]) {
  if (!counts) return UNREAD;
  if (!counts.dismissed) return "No jobs.";
  return `${plural(counts.dismissed, "job")}, ${counts.dismissed_by.owner ?? 0} by you.`;
}

/** The search in the ads, as it is typed. */
function Search({
  find,
  ref,
}: {
  find: Find;
  ref?: RefObject<HTMLInputElement | null>;
}) {
  return (
    <Field label="Search the ads">
      <Input
        ref={ref}
        type="search"
        placeholder="A title, company or place"
        aria-keyshortcuts={ref && "/"}
        value={find.search}
        onChange={(event) => find.setSearch(event.target.value)}
      />
    </Field>
  );
}

/** Where the filters are open: beside the ads, or over them. */
export type Filtering = "" | "beside" | "over";

/** Beside the ads: what is looked for, the search, and the places near by. */
export function Side({
  find,
  filtering,
  setFiltering,
  searchRef,
}: {
  find: Find;
  /** Whether the filters are open here. */
  filtering: boolean;
  setFiltering: (where: Filtering) => void;
  searchRef: RefObject<HTMLInputElement | null>;
}) {
  const preferences = usePreferences();
  const collection = useVisits();
  const looking = inSentences(
    preferences.data?.sections
      .find(({ section }) => section === "looking_for")
      ?.items.map((item) => String(item.text)) ?? [],
  );
  const failing = collection.data?.sources_failing;
  return (
    <aside className="stack l" aria-label="Looking for">
      <div className="stack s">
        <h2 className="ch-sign">Looking for</h2>
        <p className="looking">
          {preferences.isError
            ? "Could not read what you look for."
            : preferences.data
              ? looking || "You have not said yet what you look for."
              : UNREAD}
        </p>
        <a className="ch-link" href={href("preferences")}>
          {preferences.data && !looking ? "Write it down" : "Change this"}
        </a>
      </div>
      <Search find={find} ref={searchRef} />
      {filtering ? (
        <Sheet
          title="Filter"
          className="filters"
          end={
            find.filtered ? (
              <TextButton onClick={find.clearFilters}>Clear</TextButton>
            ) : (
              <CloseButton onClick={() => setFiltering("")} />
            )
          }
        >
          <Fields find={find} />
        </Sheet>
      ) : (
        <Button onClick={() => setFiltering("beside")}>Filter</Button>
      )}
      <hr />
      <div className="stack s">
        <strong>Where jobs come from</strong>
        <span>{sourcesLine(collection)}</span>
        {/* An empty list says it in its middle. */}
        {!!failing && find.rows.length > 0 && (
          <strong>{plural(failing, "source")} could not be read.</strong>
        )}
        <a className="ch-link" href={href("sources")}>
          See the sources
        </a>
      </div>
      <div className="stack s">
        <strong>Put aside</strong>
        <span>{asideLine(find.dismissed)}</span>
        <a
          className="ch-link"
          href={href("jobs", {}, { section: "dismissed" })}
        >
          Look through them
        </a>
      </div>
    </aside>
  );
}

/** The way to what was put aside, with how much that is. */
export const ToAside = ({ find }: { find: Find }) => (
  <a className="ch-link" href={href("jobs", {}, { section: "dismissed" })}>
    Put aside, {find.dismissed?.dismissed ?? UNREAD}
  </a>
);

/**
 * The same places in one row above the ads, where there is no side. A phone
 * has room for the filter and the order, and says only what is wrong with the
 * sources: the way to them is in More, that to the jobs put aside below the ads.
 */
export function Near({
  find,
  onFilter,
  order,
}: {
  find: Find;
  onFilter: () => void;
  order: ReactNode;
}) {
  const { data, start, retry } = useVisits();
  // An empty list says it in its middle.
  const failing = find.rows.length > 0 && data?.sources_failing;
  return (
    <div className="ch-acts toolrow near">
      <Button onClick={onFilter}>Filter</Button>
      {!!find.rows.length && !!data?.enabled_sources && start}
      <span className="only-phone">{order}</span>
      <span className="no-phone">
        <ToAside find={find} />
      </span>
      <a
        className={cx("ch-link", !retry && !failing && "no-phone")}
        href={href("sources")}
      >
        Sources,{" "}
        {retry
          ? "no internet"
          : failing
            ? `${formatNumber(failing)} not read`
            : (data?.source_count ?? UNREAD)}
      </a>
    </div>
  );
}

/** The search and the filters over the ads, where there is no side. */
export function FilterSheet({
  find,
  onClose,
}: {
  find: Find;
  onClose: () => void;
}) {
  return (
    <Over title="Filter" onClose={onClose}>
      <Search find={find} />
      <Fields find={find} />
      <div className="foot">
        {find.filtered && (
          <TextButton onClick={find.clearFilters}>Clear</TextButton>
        )}
        <Button main onClick={onClose}>
          Show {plural(find.total, "job")}
        </Button>
      </div>
    </Over>
  );
}
