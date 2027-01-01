// The jobs and what is decided about them: the list, page and job of the
// address, the ad the keys act on, what is picked, and every decision with its
// Undo. The page (Find.tsx) and the opened job (Job.tsx) draw what this returns.
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { ApiError } from "../../api/client";
import { usePreferences } from "../../query/preferences";
import { invalidate, POLL_MS } from "../../query/query";
import { useLastMatching } from "../../query/shell";
import { href, navigate, useRoute } from "../../shell/router";
import { Button } from "../../ui/Button";
import { DRAFT_STAYS, dropSent, hasDraft, useDraft } from "../../ui/drafts";
import { isOffline } from "../../ui/Frame";
import { isoDay, plural } from "../../ui/format";
import { usePicked } from "../../ui/Pick";
import { useSlip, type SlipAction, type SlipWords } from "../../ui/Slip";
import { useLocalDay } from "../../ui/useLocalDay";
import {
  forgetTyped,
  prefetchJob,
  reasonDraft,
  toItsDesk,
  useDecide,
  useDistinct,
  useFreshCount,
  useJob,
  useJobCounts,
  useJobList,
  useMerge,
  lost as lostTo,
  type Lost,
} from "./data";
import { isQuiet, LIST, useJobKeys } from "./keys";
import { useLeft } from "./left";
import {
  NO_FILTERS,
  PAGE,
  around,
  groupCounts,
  groupOfAside,
  leaves,
  listQuery,
  narrowed,
  neighbor,
  onPage,
  readView,
  reordered,
  keepStill,
  unmoved,
  viewQuery,
  whereTo,
  type Action,
  type Chip,
  type FilterKey,
  type Group,
  type Job,
  type JobSummary,
  type Screen,
  type Sort,
  type View,
} from "./model";
import { useChoice } from "../../ui/look";
import { useSeen } from "./seen";
import type { OpenSheet } from "./sheets";
import { isJudged } from "./summary";

/** From this many unread rows on, ads are small print. */
const MANY = 20;

type Decision = Exclude<Action, "unkeep">;
/** What a decision did, in the word of its button. */
const DONE: Record<Decision, string> = {
  shortlisted: "circled",
  dismissed: "put aside",
  new: "taken back",
  keep: "kept",
  forget: "forgotten",
};
/** What a job is again once its decision is undone. */
const AGAIN: Record<string, string> = {
  new: "new",
  shortlisted: "circled",
  dismissed: "put aside",
  keep: "hidden",
};

/** The name of a job inside a sentence. */
const named = (job: JobSummary) => (
  <strong>{job.title || "a job without a title"}</strong>
);
/** At the start of a sentence. */
const capital = (words: string) => words[0].toUpperCase() + words.slice(1);

/**
 * Why a job was put aside: one line in its slip, after the fact. What is typed
 * stays under `draft` until it is saved.
 */
function Why({
  draft,
  again,
  onSave,
}: {
  draft: string;
  /** The person starts it or goes on with it: the focus goes there. */
  again: boolean;
  onSave: (reason: string) => Promise<void>;
}) {
  const id = useId();
  const { value, change } = useDraft(draft, "");
  const [saving, setSaving] = useState(false);
  return (
    <form
      className="why"
      onSubmit={(event) => {
        event.preventDefault();
        if (saving || !value.trim()) return;
        setSaving(true);
        void onSave(value);
      }}
    >
      <label htmlFor={id}>
        Why? AI may use this reason, and the names in it, when it checks jobs
      </label>
      <input
        id={id}
        data-focus={again || undefined}
        value={value}
        onChange={(event) => change(event.target.value)}
        readOnly={saving}
        maxLength={500}
        autoComplete="off"
      />
      <Button type="submit" busy={saving && "Saving"}>
        Save
      </Button>
    </form>
  );
}

/** What was decided about a job that left the page with it. */
interface Decided {
  action: Action;
  /** The list it left: in the others it is where it belongs. */
  section: View["section"];
  /** Whether the list was read without the job since. */
  left: boolean;
}

interface Undo {
  /** The decision it reverses, by its turn. */
  id: number;
  /** Whether it was sent and not refused as a whole: then it is used up. */
  run: () => Promise<boolean>;
  running?: boolean;
}

/** What was decided today since chai was opened, for the end of the page. */
let decidedToday = { day: "", circled: 0, aside: 0 };
/** The same with some decisions more, or with less than none taken back. */
function counted(to: Action, jobs: number) {
  const day = isoDay(new Date());
  const { circled, aside } =
    decidedToday.day === day ? decidedToday : { circled: 0, aside: 0 };
  return (decidedToday = {
    day,
    circled: circled + (to === "shortlisted" ? jobs : 0),
    aside: aside + (to === "dismissed" ? jobs : 0),
  });
}

/** What the page of ads shows and does. `searchRef` is its search field. */
export function useFind(
  searchRef: RefObject<HTMLInputElement | null>,
  openSheet: OpenSheet,
) {
  useLocalDay();
  const route = useRoute();
  // Whether the new jobs have groups; null until the counts say so.
  const [grouped, setGrouped] = useState<boolean | null>(null);
  const spoken = useChoice("my-languages")[0] === "yes";
  const view = useMemo(
    () => readView(route.query, !!grouped, spoken),
    [route.query, grouped, spoken],
  );
  /** Every filter off: also the one that is on by itself. */
  const none = { ...NO_FILTERS, hide_unspoken: spoken ? "no" : "" };
  const filtered = narrowed(view);
  const { group } = view;
  const isNew = view.section === "new";
  const overall = useJobCounts(grouped === null || filtered);
  // The first verdict can arrive just after the street read its counts. Wait
  // for this visit's counts before treating a new visit as one in progress.
  const verdicts =
    grouped === null && (overall.isFetching || overall.isError)
      ? null
      : overall.data?.verdicts;
  const judged = verdicts ? isJudged(verdicts) : null;
  // The first verdict waits for the address, below.
  if (judged !== null && judged !== grouped && !(judged && grouped === false))
    setGrouped(judged);
  const { say, take } = useSlip();
  const query = useMemo(() => listQuery(view), [view]);
  // The list waits for the groups, so all jobs never show before those worth
  // a look.
  const waiting = isNew && grouped === null;
  const list = useJobList(query, { enabled: !waiting, filtered });
  // What was read before stays on the page, and can still be decided on.
  const failed =
    list.isError && !list.data ? list : waiting && overall.isError && overall;
  const fresh = useFreshCount();
  const { seen, mark } = useSeen();
  const picked = usePicked();
  const [hidden, setHidden] = useState<ReadonlyMap<string, Decided>>(
    () => new Map(),
  );
  const [today, setToday] = useState(decidedToday);
  const [cursor, setCursor] = useState("");
  const [search, setSearch] = useState(view.q);
  const focusNext = useRef<string | null>(null);
  // A page that is entered by its first or last ad, once it is read.
  const enter = useRef<"first" | "last" | null>(null);
  // Whether the opened job pushed its address: then Back is the browser's.
  const pushed = useRef(false);
  const undos = useRef<Undo[]>([]);
  // The turn of the latest decision.
  const latest = useRef(0);
  // What came of an earlier decision, said beside the latest one's slip.
  const [late, setLate] = useState<ReactNode[]>([]);
  const send = useDecide();
  const mergeTwo = useMerge();
  const distinct = useDistinct();

  const items = list.data?.items;
  // A job that was decided about stays away, until the list was read without
  // it and has it again: somebody else took the decision back.
  useEffect(() => {
    // A page seen before first comes as it was then.
    if (!items || list.isFetching) return;
    const listed = new Set(items.map((item) => item.id));
    setHidden((current) => {
      const next = [...current]
        .filter(
          ([id, was]) =>
            !was.left || was.section !== view.section || !listed.has(id),
        )
        .map(([id, was]): [string, Decided] =>
          was.left || was.section !== view.section || listed.has(id)
            ? [id, was]
            : [id, { ...was, left: true }],
        );
      return next.length === current.size &&
        next.every(([id, was]) => current.get(id) === was)
        ? current
        : new Map(next);
    });
  }, [items, list.isFetching, view.section]);
  // A kept job is only away from Hidden: elsewhere it is worth a look.
  const out = useMemo(
    () =>
      new Set(
        [...hidden]
          .filter(
            ([, { action, section }]) =>
              section === view.section &&
              (action !== "keep" || group === "hidden"),
          )
          .map(([id]) => id),
      ),
    [hidden, view.section, group],
  );
  // What was decided and is still in what was read.
  const decided = useMemo(
    () =>
      (items ?? [])
        .filter(({ id }) => out.has(id))
        .map((job) => ({ job, action: hidden.get(job.id)!.action })),
    [items, out, hidden],
  );
  const whole = JSON.stringify([
    view.section,
    view.group || "all",
    view.unclear,
    view.q,
    view.filters,
    view.sort,
  ]);
  const scope = whole + view.page;
  // One list is held on all its pages.
  const [kept, setKept] = useState<{
    whole: string;
    screen: Screen<JobSummary>;
    titles?: number;
  } | null>(null);
  const own = kept?.whole === whole ? kept : null;
  const screen = own?.screen ?? null;
  // The version of the job titles the list was opened with.
  const now = usePreferences(POLL_MS).data?.sections.find(
    ({ section }) => section === "looking_for",
  )?.version;
  const titles = own?.titles ?? now;
  /** Whether they changed elsewhere since: the order stays while it is read. */
  const old =
    view.sort === "best" &&
    !["relevant", "hidden"].includes(group) &&
    titles !== now;
  // The ads of the last search stand in for those of this one: they are not
  // what was asked for, so nothing is done with them.
  const standIn = list.isPlaceholderData && !screen;
  const settled = !!items && !list.isPlaceholderData;
  const total = Math.max(0, (list.data?.total ?? 0) - decided.length);
  const selected = view.job || cursor;
  const still = useMemo(
    () =>
      keepStill(
        screen,
        { items: items ?? [], total },
        { out, selected, page: view.page },
      ),
    [screen, items, total, out, selected, view.page],
  );
  // A list that was read some time ago is held still from its next read on.
  const holds = settled && (!!screen || !list.isFetching);
  useEffect(() => {
    if (holds && (still.screen !== screen || kept?.titles !== titles))
      setKept({ whole, screen: still.screen, titles });
  }, [holds, still, screen, whole, kept, titles]);
  const { paged } = still.screen;
  /** The ads on all pages, and those on this one. */
  const all = useMemo(
    () => still.screen.rows.filter(({ id }) => !out.has(id)),
    [still, out],
  );
  const shown = useMemo(
    () => onPage({ paged, rows: all }, view.page),
    [paged, all, view.page],
  );
  // An ad that is not in the last read keeps its place and says where it went.
  const missing = useMemo(() => {
    if (!settled) return [];
    const listed = new Set(items!.map(({ id }) => id));
    return shown.map(({ id }) => id).filter((id) => !listed.has(id));
  }, [settled, items, shown]);
  const found = useLeft(missing, (job) => !whereTo(view, job));
  const where = useMemo(() => {
    const words = new Map<string, string>();
    for (const id of missing) {
      const to = found[id] === undefined ? "" : whereTo(view, found[id]);
      if (to) words.set(id, to);
    }
    return words;
  }, [missing, found, view]);
  const rows = useMemo(
    () => shown.map((job) => found[job.id] ?? job),
    [shown, found],
  );
  /** How many came in and wait to be shown. */
  const held = standIn ? 0 : still.held.length;
  const ids = useMemo(
    () => (standIn ? [] : rows.map((row) => row.id)),
    [rows, standIn],
  );
  const active = view.job || cursor || (ids[0] ?? "");
  const row = rows.find((job) => job.id === view.job);
  const opened = useJob(view.job, row);
  // The opened job can be in another group than the list beside it.
  const away = row ? undefined : opened.job;

  /** Another list starts at its first page; `push` keeps the way back. */
  const setView = useCallback(
    (patch: Partial<View>, push = false) =>
      navigate(
        href("jobs", {}, viewQuery({ ...view, page: 1, job: "", ...patch })),
        { replace: !push },
      ),
    [view],
  );
  // The first verdict arrives while there is one list: it stays on the
  // screen, as All new, and the groups appear above it.
  useEffect(() => {
    if (grouped !== false || !judged) return;
    if (isNew) setView({ group: "all", page: view.page, job: view.job });
    setGrouped(true);
  }, [grouped, judged, isNew, view.page, view.job, setView]);

  // The search field writes the address once typing pauses.
  useEffect(() => setSearch(view.q), [view.q]);
  useEffect(() => {
    if (search === view.q) return;
    const timer = setTimeout(() => setView({ q: search }), 250);
    return () => clearTimeout(timer);
  }, [search, view.q, setView]);

  // Another list starts without a place or picks. When the groups go away by
  // themselves, both stay.
  const clearPicks = picked.clear;
  const place = useRef({ scope, grouped });
  useEffect(() => {
    const last = place.current;
    place.current = { scope, grouped };
    if (last.scope === scope || last.grouped !== grouped) return;
    setCursor("");
    clearPicks();
  }, [scope, grouped, clearPicks]);
  // The keys act on the first ad without its being chosen. When a change
  // elsewhere puts another one first, they stay with the one that was read.
  const lead = useRef({ scope: "", grouped, id: "" });
  useLayoutEffect(() => {
    const { id, ...last } = lead.current;
    const implied = !view.job && !cursor;
    const same = implied && (last.scope === scope || last.grouped !== grouped);
    lead.current = { scope, grouped, id: (implied && ids[0]) || "" };
    if (same && id && id !== ids[0] && !hidden.has(id)) setCursor(id);
  }, [view.job, cursor, ids, hidden, scope, grouped]);
  // The last order that had the active job, to go on from where it was.
  const order = useRef<string[]>([]);
  // Where the person is, for an answer that comes later.
  const spot = useRef("");
  const openedId = useRef("");
  useLayoutEffect(() => {
    openedId.current = view.job;
    if (ids.includes(active)) order.current = ids;
    spot.current = scope + active;
  }, [ids, active, scope, view.job]);

  // The opened job is read, and the next one is read ahead.
  useEffect(() => {
    if (view.job) mark([view.job]);
  }, [view.job, mark]);
  const ahead = view.job && ids[ids.indexOf(view.job) + 1];
  useEffect(() => {
    if (ahead) prefetchJob(ahead);
  }, [ahead]);

  // Back from a job, the page of ads is where it was left, at that ad.
  const last = useRef({ job: "", top: 0 });
  useLayoutEffect(() => {
    const from = last.current.job;
    last.current.job = view.job;
    if (from === view.job) return;
    window.scrollTo(0, view.job ? 0 : last.current.top);
    if (view.job) return;
    setCursor(from);
    focusNext.current = from;
  }, [view.job]);
  // The focus follows to the next ad.
  useLayoutEffect(() => {
    const id = focusNext.current;
    if (id == null) return;
    const ad = document.querySelector(`[data-job="${CSS.escape(id)}"]`);
    if (!ad) return;
    focusNext.current = null;
    ad.querySelector("a")?.focus({ preventScroll: true });
    ad.scrollIntoView({ block: "nearest" });
  });
  // A page can end up empty once its jobs are decided: the last one has some.
  useEffect(() => {
    if (!settled || !paged) return;
    if (!ids.length && view.page > 1)
      setView({ page: Math.ceil(all.length / PAGE) || 1 });
    const end = enter.current;
    if (!end || !ids.length) return;
    enter.current = null;
    const id = ids.at(end === "first" ? 0 : -1)!;
    if (view.job) setView({ page: view.page, job: id });
    else {
      setCursor(id);
      focusNext.current = id;
    }
  }, [settled, paged, ids, all, view.page, view.job, setView]);

  const offset = (view.page - 1) * PAGE;
  /** Whether the list goes on after this page. */
  const after = paged && all.length > view.page * PAGE;
  /** Go to another page of a long list, at its first or last ad. */
  function turn(step: number, at: "first" | "last" | null = null) {
    enter.current = at;
    setView({ page: view.page + step, job: view.job }, !view.job);
    if (!at) window.scrollTo(0, 0);
  }
  /** Move by one ad, over the end of a page to the next one. */
  function move(step: number) {
    const all = around(ids, order.current, active);
    // Without a chosen ad, the first key goes to the first one.
    const index = view.job || cursor ? all.indexOf(active) : -1;
    if (index + step >= all.length && after) return turn(1, "first");
    if (index >= 0 && index + step < 0 && view.page > 1)
      return turn(-1, "last");
    const next = all[Math.max(0, Math.min(all.length - 1, index + step))];
    if (!next) return;
    if (view.job) return setView({ page: view.page, job: next });
    setCursor(next);
    focusNext.current = next;
  }
  /** The focus goes to an ad unless something beside the page of ads has it. */
  function focusOn(id: string) {
    const at = document.activeElement;
    if (isQuiet(at) || at?.closest("[data-job], .ch-slip"))
      focusNext.current = id;
  }
  /** Once `gone` leave the list, go on with the job after them; returns it. */
  function advance(gone: string[]) {
    if (!gone.includes(active)) return active;
    const rest = around(ids, order.current, active).filter(
      (id) => !gone.includes(id) || id === active,
    );
    let next = neighbor(rest, active);
    if (gone.includes(next)) next = "";
    if (view.job) {
      setView({ page: view.page, job: next });
      return next;
    }
    setCursor(next);
    if (next) focusOn(next);
    return next;
  }
  /**
   * Jobs leave the page with a decision, and with them the ads that only kept
   * their place. Returns the job to go on with.
   */
  function leave(list: string[], action: Action) {
    setHidden(
      (current) =>
        new Map([
          ...current,
          ...list.map(
            (id) =>
              [id, { action, section: view.section, left: false }] as const,
          ),
        ]),
    );
    const rest = [...where.keys()].filter((id) => !list.includes(id));
    if (rest.length)
      setKept({
        whole,
        titles,
        screen: {
          ...still.screen,
          rows: still.screen.rows.filter(({ id }) => !rest.includes(id)),
        },
      });
    return advance([...list, ...rest]);
  }
  const unhide = (list: string[]) =>
    setHidden((current) => {
      const next = new Map(current);
      for (const id of list) next.delete(id);
      return next;
    });

  const forgetUndo = (entry: Undo) => {
    undos.current = undos.current.filter((item) => item !== entry);
  };
  /** Say what did not work; an earlier turn never takes the latest slip. */
  const refuse = (turn: number, text: ReactNode, actions?: SlipAction[]) => {
    if (turn === latest.current) say({ text, actions, stays: "refused" });
    else setLate((current) => [...current, text]);
  };
  const sayOffline = (turn = latest.current, actions?: SlipAction[]) =>
    refuse(turn, "You are offline. Nothing was changed.", actions);
  /**
   * Say why nothing is known to have been done: `deed` is "X was not put
   * aside", `doubt` "whether X was put aside". After an unknown answer `z`
   * would undo another decision than the one the person means, so nothing
   * decided before it can be undone by a key any more.
   */
  const sayLost = (
    turn: number,
    why: Lost,
    deed: ReactNode,
    doubt: ReactNode,
    actions?: SlipAction[],
  ) => {
    if (why === "offline") return sayOffline(turn, actions);
    if (why === "unknown")
      undos.current = undos.current.filter((item) => item.id > turn);
    refuse(
      turn,
      why === "refused" ? (
        <>{deed}. Try again.</>
      ) : (
        <>Chai did not answer. Check the list to see {doubt}.</>
      ),
      actions,
    );
  };
  /**
   * Undo one decision: the latest, or the one a slip names. It stays the
   * next one to undo until it was sent and not refused.
   */
  async function undo(id?: number) {
    const entry = undos.current
      .filter((item) => !item.running && (id == null || item.id === id))
      .at(-1);
    if (!entry) return;
    if (isOffline()) return sayOffline();
    take();
    entry.running = true;
    if (await entry.run()) forgetUndo(entry);
    entry.running = false;
  }

  /**
   * Circle, put aside, take back, keep or forget jobs, as the person saw them.
   * Offline, or if one has changed since, nothing is done. The jobs leave the
   * list at once and the next one follows; a failure brings them back and says
   * why. A decision that its own answer confirmed can be undone, except
   * forgetting.
   */
  async function decide(seen: JobSummary[], to: Decision) {
    const moving = seen.filter((job) => job.triage !== to);
    if (!moving.length) return picked.clear();
    if (isOffline()) return sayOffline();
    picked.clear();
    const one = moving.length === 1 ? moving[0] : null;
    const what = one ? named(one) : plural(moving.length, "job");
    const was = one ? "was" : "were";
    // What is not known to be as it is shown is not decided on.
    const unread = missing.filter((id) => !found[id]);
    const now = new Map(
      rows
        .filter(({ id }) => !unread.includes(id))
        .map((job) => [job.id, job as JobSummary]),
    );
    if (away) now.set(away.id, away);
    if (!moving.every((job) => unmoved(job, now.get(job.id)))) {
      void invalidate(["jobs"]);
      return say({
        text: (
          <>
            {one ? what : <>Some of the {what}</>} changed somewhere else.
            Nothing was done.
          </>
        ),
        stays: "refused",
      });
    }
    let turn = (latest.current += 1);
    const movingIds = moving.map((job) => job.id);
    const before = active;
    const leaving = to === "forget" || leaves(view, to);
    let next = before;
    if (leaving) next = leave(movingIds, to);
    /** Bring jobs back, and the place while nobody has moved on. */
    const bringBack = (list: string[]) => {
      unhide(list);
      if (!one || to === "forget") return;
      if (turn !== latest.current || spot.current !== scope + next) return;
      goTo(before);
    };
    const answer = send(to, moving);
    // Undo is ready at once: `z` pressed while the request is on its way
    // waits for it, then turns it back.
    let undone = false;
    const entry: Undo = {
      id: turn,
      run: async () => {
        undone = true;
        // From here on the Undo speaks for its decision.
        const at = (turn = latest.current += 1);
        const from = spot.current;
        const outcome = await answer;
        if (typeof outcome === "string" || !outcome.done.length) return true;
        // They go back to where they were, each with its own reason.
        const back = moving[0].triage as Action;
        const groups = new Map<string, JobSummary[]>();
        for (const job of outcome.done) {
          const reason = job.dismissal?.reason ?? "";
          groups.set(reason, [...(groups.get(reason) ?? []), job]);
        }
        let turned = 0;
        let refused = 0;
        for (const [reason, group] of groups) {
          const result = isOffline()
            ? "offline"
            : await send(to === "keep" ? "unkeep" : back, group, reason);
          if (typeof result === "string") {
            // The ads say themselves where they are now.
            if (result === "unknown") unhide(group.map((job) => job.id));
            const sent = turned + refused > 0;
            sayLost(
              at,
              sent ? "unknown" : result,
              <>
                {what} {was} not changed back
              </>,
              <>
                whether {what} {was} changed back
              </>,
            );
            return sent || result === "unknown";
          }
          unhide(result.done.map((job) => job.id));
          turned += result.done.length;
          refused += result.failed.length;
        }
        if (!turned) {
          refuse(at, <>{what} changed somewhere else, so it stays as it is.</>);
          return true;
        }
        if (one && at === latest.current && spot.current === from) goTo(one.id);
        setToday(counted(to, -turned));
        // chai cannot put a job aside in the name of somebody else.
        const nowYours =
          back === "dismissed" &&
          outcome.done.some((job) => job.dismissal?.by !== "owner");
        const said = (
          <>
            {one ? what : plural(turned, "job")} {turned > 1 ? "are" : "is"}{" "}
            {AGAIN[to === "keep" ? to : back]} again{nowYours && ", now by you"}
            .
          </>
        );
        if (refused)
          refuse(
            at,
            <>
              {said} {refused} changed somewhere else.
            </>,
          );
        else if (at === latest.current) say({ text: said });
        return true;
      },
    };
    if (to !== "forget") undos.current = [...undos.current.slice(-19), entry];
    const outcome = await answer;
    if (typeof outcome === "string") {
      forgetUndo(entry);
      if (leaving) bringBack(movingIds);
      return sayLost(
        turn,
        outcome,
        <>
          {what} {was} not {DONE[to]}
        </>,
        <>
          whether {what} {was} {DONE[to]}
        </>,
      );
    }
    const { done, failed } = outcome;
    if (to === "forget") done.forEach((job) => forgetTyped(job.id));
    setToday(counted(to, done.length));
    if (!done.length) forgetUndo(entry);
    if (failed.length) {
      if (leaving) bringBack(failed.map((item) => item.id ?? ""));
      const gone = failed.every((item) => item.code === "not_found");
      return refuse(
        turn,
        <>
          {one ? (
            what
          ) : (
            <>
              {failed.length} of {what}
            </>
          )}{" "}
          {failed.length > 1 ? "were" : "was"} not {DONE[to]}
          {gone
            ? `. ${failed.length > 1 ? "They are" : "It is"} no longer here.`
            : failed.some((item) => item.code === "conflict")
              ? ", because of a change somewhere else. Try again."
              : ". Try again."}
        </>,
      );
    }
    // Answers can arrive out of order: only the latest decision says what was
    // done, so an earlier one landing late never replaces its slip. Its Undo
    // stays on z and ⌘Z.
    if (undone || turn !== latest.current) return;
    const aside = to === "dismissed";
    const write = () => say(slip(true));
    const goOn = { label: "Go on writing", run: write };
    const draft = aside ? reasonDraft(done) : "";
    /** Whether the slip has the line for the reason, or only the way to it. */
    const writes = (again: boolean) => aside && (again || hasDraft(draft));
    // Undo still belongs to the whole decision, even after a partial save.
    let remaining = done;
    let answerLost = false;
    /** Keep the reason for jobs whose save is still unconfirmed. */
    async function addReason(reason: string) {
      const saved = await send("dismissed", remaining, reason.trim());
      if (typeof saved === "string" || !saved.done.length) {
        // A refused retry can mean the first save advanced the versions.
        answerLost ||= saved === "unknown";
        const why = typeof saved === "string" ? saved : "refused";
        return sayLost(
          entry.id,
          answerLost ? "unknown" : why,
          "Your reason was not saved",
          "whether your reason was saved",
          [goOn],
        );
      }
      if (saved.failed.length) {
        remaining = remaining.filter((job) =>
          saved.failed.some(({ id }) => id === job.id),
        );
        return refuse(
          entry.id,
          `Your reason was saved for ${plural(saved.done.length, "job")}. Try again for ${plural(remaining.length, "job")}.`,
          [goOn],
        );
      }
      if (!dropSent(draft, reason) && entry.id === latest.current)
        say({ text: "Your reason is saved." });
    }
    const slip = (again = false): SlipWords => ({
      text:
        remaining === done ? (
          <>
            {capital(DONE[to])} {what}.
          </>
        ) : (
          `Reason for ${plural(remaining.length, "job")}.`
        ),
      actions:
        // A reason whose answer was lost leaves no Undo behind.
        to === "forget" || (again && !undos.current.includes(entry))
          ? undefined
          : [
              { label: "Undo", undo: true, run: () => void undo(entry.id) },
              ...(aside && !writes(again)
                ? [{ label: "Say why", run: write }]
                : []),
              ...toItsDesk(outcome.application),
            ],
      children: writes(again) && (
        <Why draft={draft} again={again} onSave={addReason} />
      ),
      onClose: () => {
        if (aside && hasDraft(draft))
          say({ text: DRAFT_STAYS, actions: [goOn] });
      },
    });
    say(slip());
  }

  /** Make one job of two records of it: `other` stays and gets the rest. */
  async function merge(job: Job, other: JobSummary) {
    if (isOffline()) return sayOffline();
    const turn = (latest.current += 1);
    leave([job.id], "forget");
    try {
      await mergeTwo.mutateAsync({ job, target: other });
      forgetTyped(job.id);
      say({
        text: (
          <>
            {named(job)} is part of {named(other)} now.
          </>
        ),
      });
    } catch (error) {
      unhide([job.id]);
      if (error instanceof ApiError && error.code === "application_in_progress")
        return refuse(
          turn,
          "Both jobs have an open application. Close one of them, then merge.",
        );
      sayLost(
        turn,
        lostTo(error),
        "The two jobs were not merged",
        "whether the two jobs were merged",
      );
    }
  }
  /** Remember that two jobs that look alike are not the same. */
  async function keepBoth(job: Job, other: JobSummary) {
    if (isOffline()) return sayOffline();
    const turn = latest.current;
    try {
      await distinct.mutateAsync({ id: job.id, otherId: other.id });
      say({ text: "Both stay, as two jobs." });
    } catch (error) {
      sayLost(
        turn,
        lostTo(error),
        "This was not kept",
        "whether both are kept",
      );
    }
  }

  /** Go back to a job whose decision did not stay. */
  function goTo(id: string) {
    if (openedId.current) return setView({ page: view.page, job: id });
    setCursor(id);
    focusOn(id);
  }

  // Picked jobs stay as they were when they were picked.
  const [picks, setPicks] = useState({
    ids: picked.ids,
    jobs: [] as JobSummary[],
  });
  if (picks.ids !== picked.ids)
    setPicks({
      ids: picked.ids,
      jobs: rows
        .filter((job) => picked.ids.has(job.id))
        .map((job) => picks.jobs.find((item) => item.id === job.id) ?? job),
    });
  const pickedJobs = picks.jobs.filter((job) => ids.includes(job.id));
  // A key never falls back to a job that was not picked.
  const lost = screen
    ? [...picked.ids].filter((id) => !all.some((job) => job.id === id)).length
    : 0;
  useEffect(() => {
    if (lost > 0)
      say({
        text: `${plural(lost, "picked job")} left this list.`,
        stays: "refused",
      });
  }, [lost, say]);
  /** Say that nothing is left of what was picked. */
  function dropPicks() {
    picked.clear();
    say({
      text: "The picked jobs left this list. Nothing was done.",
      stays: "refused",
    });
  }

  /** Show a job on its own page; Back leads to the page of ads. */
  function openJob(id: string) {
    if (!view.job) last.current.top = window.scrollY;
    pushed.current = !view.job;
    setView({ page: view.page, job: id }, !view.job);
  }
  /** From a job back to the page of ads. */
  function close() {
    if (pushed.current) {
      pushed.current = false;
      history.back();
    } else setView({ page: view.page });
  }

  useJobKeys(
    {
      active,
      current: view.job
        ? opened.job && (row ?? away)
        : rows.find((job) => job.id === active),
      pickedJobs,
      dropPicks,
      move,
      decide: (jobs, to) => decide(jobs, to),
      undo: () => void undo(),
      picked,
      ids,
      open: !!view.job,
      openJob,
      close,
      setCorrecting: (job) => openSheet({ kind: "correct", job }),
    },
    searchRef,
  );

  /**
   * Show the list as it is now. What came or changed stands on its first page;
   * there the place in the list stays. The button goes, so the focus goes to the
   * list.
   */
  function showArrivals() {
    document.getElementById(LIST)?.focus({ preventScroll: true });
    if (active) setCursor(active);
    setKept(null);
    // The job titles, or the first page, may have been read before the ads.
    if (old || view.page > 1) void invalidate(["jobs"]);
    if (view.page > 1) setView({});
  }

  // Counts for the same search, or without one those of all jobs.
  const counts =
    list.data?.counts ?? ((!filtered && overall.data) || undefined);
  // The decided jobs of a list of new ones are still in what was counted.
  const groups = counts && groupCounts(counts, isNew ? decided : []);
  // While chai checks the new jobs, each verdict moves one: that is said once,
  // when the checks rest. With the checks off another program can do them, and
  // only once all are checked is it known to be done.
  const checks = useLastMatching();
  const rests =
    checks?.state === "off"
      ? !groups?.unchecked
      : checks &&
        !checks.checking &&
        !["judging", "starting"].includes(checks.state);
  /** What changed the order since the list was opened, if that is to be said. */
  const changed = held
    ? ""
    : old
      ? "What you look for"
      : rests && settled && reordered(all, items)
        ? "The list"
        : "";
  // What waits is not in the list yet. A group is only a part of these jobs.
  const waits =
    (view.group && view.group !== "all") || groupOfAside(view) ? 0 : held;
  const known = overall.data;
  const every = known && {
    new: groupCounts(known, isNew ? decided : []).all,
    dismissed: known.dismissed,
    all: known.all,
  };
  const matching = {
    new: groups?.all,
    dismissed: counts?.dismissed,
    all: counts?.all,
  }[view.section];
  return {
    view,
    filtered,
    /** Whether the new jobs have groups; null until that is known. */
    grouped,
    /** The group asked for, also while nothing is read yet. */
    group: readView(route.query, grouped !== false).group || "all",
    rows,
    /** The rows only stand in until the ones asked for arrive. */
    standIn,
    /** Where the ads went that only keep their place, in words. */
    where,
    held,
    checks,
    changed,
    old,
    /** The jobs of the list, on every page. */
    total: Math.max(total - held, all.length),
    /** Whether the list is read page by page, and what is around this page. */
    paged,
    offset,
    after,
    turn,
    /** The jobs in each group. */
    counts: groups,
    /** Who put the jobs aside. */
    asideBy: counts?.dismissed_by,
    /** All jobs of this kind that match, and all there are. */
    matching: matching && matching - waits,
    every: every?.[view.section],
    city: list.data?.city,
    unclearCount: settled ? (list.data?.unclear_count ?? 0) : 0,
    toggleUnclear: () =>
      setView({
        unclear: view.unclear ? undefined : view.page,
        page: view.unclear ?? 1,
      }),
    setPlace: (circle: string) =>
      setView({
        filters: { ...view.filters, circle, location: "" },
        unclear: undefined,
      }),
    unspoken: settled ? list.data?.unspoken_required : undefined,
    unknown: settled ? list.data?.unknown_fields : undefined,
    /** Keep the other filters when showing jobs with missing details. */
    showUnknown: (fields: FilterKey[]) => {
      const filters = { ...view.filters };
      for (const field of fields) filters[field] = "unknown";
      if (fields.includes("requires") && filters.signal === "language_required")
        filters.signal = "";
      setView({ filters });
    },
    fresh,
    dismissed: overall.data ?? (filtered ? undefined : counts),
    today: today.day === isoDay(new Date()) ? today : undefined,
    seen,
    mark,
    /** Too many for large print. It does not change while the list is read. */
    many: paged || still.screen.rows.length >= MANY,
    loading: list.isPending && !failed,
    failed,
    /**
     * What the page stands on: a line says when it could not be read again.
     * The opened job says itself that it is gone or changed.
     */
    reads: opened.gone || opened.behind ? [list] : [list, opened.query],
    late,
    forgetLate: () => setLate([]),
    search,
    setSearch,
    setCursor,
    picked,
    pickedJobs,
    ids,
    decide,
    merge,
    keepBoth,
    showArrivals,
    /** The opened job in the list, from 0; below that it is in another one. */
    index: view.job ? ids.indexOf(view.job) : -1,
    /** The opened job itself, as far as it is read. */
    opened,
    move,
    openJob,
    close,
    showGroup: (group: Group) => setView({ group }),
    setFilter: (key: FilterKey, value: string) =>
      setView({ filters: { ...view.filters, [key]: value || none[key] } }),
    setSort: (sort: Sort) => setView({ sort }),
    /** Take one filter away, or the search. */
    dropFilter: (key: Chip["key"]) =>
      key === "q"
        ? setSearch("")
        : setView({ filters: { ...view.filters, [key]: none[key] } }),
    /** Show the whole list again; who put a job aside is a group, not a filter. */
    clearFilters: () => {
      setSearch("");
      setView({
        q: "",
        unclear: undefined,
        filters: { ...none, dismissed_by: groupOfAside(view) },
      });
    },
  };
}
export type Find = ReturnType<typeof useFind>;
