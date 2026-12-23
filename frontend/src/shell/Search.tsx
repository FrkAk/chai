import {
  useEffect,
  useId,
  useMemo,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useSearch } from "../query/search";
import type { StageKey } from "../screens/applications/words";
import { jobLink } from "../screens/jobs/link";
import { formatNumber } from "../ui/format";
import { choose, isDark } from "../ui/look";
import { Lamp, Mark } from "../ui/Marks";
import { Over } from "../ui/Over";
import { Trouble } from "../ui/Trouble";
import { useSettled } from "../ui/useSettled";
import { href, navigate, type RouteId } from "./router";
import { ROUTES } from "./routes";
import "./shell.css";

/** What became of a job. */
const JOB_STATES: Record<string, string> = {
  new: "New",
  shortlisted: "Circled",
  dismissed: "Put aside",
};

/** What stands beside an application that is ready or further. */
const STAGES: Partial<Record<StageKey, ReactNode>> = {
  ready: <Lamp>Ready</Lamp>,
  applied: <Mark is="applied" />,
  interview: <Mark is="interview" />,
  offer: <Mark is="offer" />,
  closed: <Mark is="closed" />,
};

/** The five places, offered before anything is typed. */
const PLACES: RouteId[] = ["street", "desk", "jobs", "profile", "settings"];

interface Found {
  id: string;
  label: string;
  /** The company of a job, and where it is. */
  sub?: string;
  /** What is on the right: its state. */
  state?: ReactNode;
  /** It shows the rest of its group. */
  rest?: boolean;
  run: () => void;
}

/** Whether every typed word begins a word of the text. */
function fits(text: string, typed: string) {
  const words = text.toLowerCase().split(/[\s,?]+/);
  return typed
    .split(/\s+/)
    .every((part) => words.some((word) => word.startsWith(part)));
}

/** Search: applications and jobs, the places of chai, and what can be done. */
export default function Search({
  onClose,
  onAdd,
  onKeys,
  onSignOut,
}: {
  onClose: () => void;
  onAdd: () => void;
  onKeys: () => void;
  onSignOut: () => void;
}) {
  const [typed, setTyped] = useState("");
  /** The row the arrow keys are on; none until one of them is pressed. */
  const [on, setOn] = useState(-1);
  const id = useId();
  const query = typed.trim();
  const settled = useSettled(query, 150);
  const { applications, jobs, totals, loading, failed, retry } =
    useSearch(settled);

  const groups = useMemo(() => {
    const term = query.toLowerCase();
    const pages = term
      ? (Object.keys(ROUTES) as RouteId[]).filter((page) => {
          const { path, title, words = "" } = ROUTES[page];
          return (
            page !== "lost" &&
            !path.includes(":") &&
            fits(`${title} ${words}`, term)
          );
        })
      : PLACES;
    const look = isDark() ? "light" : "dark";
    const rows: { title: string; items: Found[] }[] = [
      {
        title: "Go to",
        items: pages.map((page) => ({
          id: page,
          label: ROUTES[page].title,
          run: () => navigate(href(page)),
        })),
      },
      {
        title: "Do",
        items: [
          { id: "add", label: "Add a job", run: onAdd },
          {
            id: "look",
            label: `Switch to ${look}`,
            run: () => choose("look", look),
          },
          { id: "keys", label: "Show the keyboard shortcuts", run: onKeys },
          { id: "out", label: "Sign out", run: onSignOut },
        ].filter((item) => !term || fits(item.label, term)),
      },
      {
        title: "Applications",
        items: applications.map((item) => ({
          id: item.id,
          label: item.title,
          sub: item.company,
          state: STAGES[item.stage] ?? item.status,
          run: () => navigate(href("application", { id: item.id })),
        })),
      },
      {
        title: "Jobs",
        items: jobs.map((job) => ({
          id: job.id,
          label: job.title || "A job without a title",
          sub: [job.company, job.location].filter(Boolean).join(", "),
          state: `${JOB_STATES[job.triage]}${job.unlisted ? ", no longer listed" : ""}`,
          run: () => navigate(href("jobs", {}, jobLink(job.id, job.triage))),
        })),
      },
    ];
    if (totals.applications > applications.length)
      rows[2].items.push({
        id: "all-applications",
        label: `Show all ${formatNumber(totals.applications)} applications`,
        rest: true,
        run: () => navigate(href("applications", {}, { q: query })),
      });
    if (totals.jobs > jobs.length)
      rows[3].items.push({
        id: "all-jobs",
        label: `Show all ${formatNumber(totals.jobs)} jobs`,
        rest: true,
        run: () => navigate(href("jobs", {}, { section: "all", q: query })),
      });
    return rows.filter((group) => group.items.length);
  }, [
    query,
    applications,
    jobs,
    totals.applications,
    totals.jobs,
    onAdd,
    onKeys,
    onSignOut,
  ]);
  const flat = groups.flatMap((group) => group.items);
  const current = Math.min(on, flat.length - 1);
  const domId = (item: Found) => `${id}-${item.id}`;
  const currentId = flat[current] && domId(flat[current]);
  useEffect(() => {
    if (currentId)
      document.getElementById(currentId)?.scrollIntoView({ block: "nearest" });
  }, [currentId]);

  function run(item: Found | undefined) {
    if (!item) return;
    onClose();
    item.run();
  }
  function onKeyDown(event: KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && flat.length) {
      event.preventDefault();
      const from = current < 0 && step < 0 ? 0 : current;
      setOn((from + step + flat.length) % flat.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      run(flat[Math.max(current, 0)]);
    }
  }

  return (
    <Over title="Search" onClose={onClose}>
      <div className="ch-field">
        <label htmlFor={`${id}-in`}>
          A job, a company, or what you want to do
        </label>
        <input
          id={`${id}-in`}
          data-focus=""
          className="ch-in"
          type="text"
          role="combobox"
          aria-expanded="true"
          aria-controls={`${id}-list`}
          aria-activedescendant={currentId}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
          value={typed}
          onChange={(event) => {
            setTyped(event.target.value);
            setOn(-1);
          }}
          onKeyDown={onKeyDown}
        />
      </div>
      <div
        className="found"
        id={`${id}-list`}
        role="listbox"
        aria-label="Results"
        hidden={!flat.length}
      >
        {groups.map((group) => (
          <div key={group.title} role="group" aria-label={group.title}>
            <h2 className="ch-sign" aria-hidden="true">
              {group.title}
            </h2>
            <div className="ch-rows" role="presentation">
              {group.items.map((item) => (
                <div
                  key={item.id}
                  id={domId(item)}
                  role="option"
                  aria-selected={item === flat[current]}
                  className={item.rest ? "ch-link" : undefined}
                  onClick={() => run(item)}
                >
                  {item.sub === undefined ? (
                    item.label
                  ) : (
                    <div className="ch-row">
                      <div className="grow">
                        <strong>{item.label}</strong>
                        <br />
                        {item.sub}
                      </div>
                      {item.state}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      <div role="status">
        {!flat.length &&
          !failed &&
          (query.length < 2 ? (
            "Type one more letter."
          ) : loading || settled !== query ? (
            "Searching"
          ) : (
            <>
              <div className="ch-lead">Nothing matches “{query}”</div>
              <p>
                Chai looks in titles, companies, places and the text of every
                ad.
              </p>
            </>
          ))}
      </div>
      {failed && (
        <Trouble
          title="Could not search everything"
          onRetry={retry}
          trying={loading}
        >
          Some of your jobs and applications may be missing here. Nothing is
          lost.
        </Trouble>
      )}
    </Over>
  );
}
