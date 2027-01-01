import { useIsMutating, useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useId, useState } from "react";
import { api, ApiError, call, type Schema } from "../../api/client";
import { usePreferences } from "../../query/preferences";
import { shellKeys, useMatching } from "../../query/shell";
import { loaded } from "../../shell/Broken";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { plural } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useEntries, useHighlights, useProfile } from "../profile/data";
import { firstAi, forgetFirstAi, keepFirstAi } from "../ai/firstAi";
import {
  DETAILS,
  PROGRAMS,
  problemOf,
  reported,
  usesOf,
  usesWords,
} from "../ai/programs";
import { Held } from "../settings/AiParts";
import { WhatGoes } from "../settings/Background";
import { permission, useUpdateMatching } from "../settings/queries";
import { useChoice, type Checks } from "../settings/useYourAi";
import type { SourceView } from "../sources/model";

/** Profile, preferences and schedules load with the review, before any button. */
const Summary = lazy(() => loaded(() => import("./Summary")));

/** Read every page. An incomplete list cannot describe what Start releases. */
async function sites(signal: AbortSignal) {
  const list: SourceView[] = [];
  for (;;) {
    const { items, total } = await call(
      api.GET("/api/v1/sources", {
        params: { query: { limit: 500, offset: list.length } },
        signal,
      }),
    );
    list.push(...items);
    if (list.length === total && new Set(list.map((s) => s.id)).size === total)
      return list;
    if (!items.length || list.length >= total)
      throw Error("The list of sites changed.");
  }
}

/** A visit owns these answers. A poll can invalidate them but cannot replace them. */
function useReview(checks: ReturnType<typeof useMatching<Checks>>) {
  const visit = useId();
  const profile = useProfile();
  const entries = useEntries();
  const lines = useHighlights();
  const wishes = usePreferences();
  // Settings can be left while a save is on its way: a read now would miss it.
  const saving = useIsMutating({ mutationKey: shellKeys.matching });
  return useQuery({
    enabled: !saving,
    queryKey: ["review", visit],
    gcTime: 0,
    staleTime: Infinity,
    refetchInterval: false,
    queryFn: async ({ signal }) => {
      const fresh = { throwOnError: true };
      const [
        person,
        jobs,
        highlights,
        preferences,
        matching,
        list,
        collection,
        automation,
        text,
      ] = await Promise.all([
        profile.refetch(fresh),
        entries.refetch(fresh),
        lines.refetch(fresh),
        wishes.refetch(fresh),
        checks.refetch(fresh),
        sites(signal),
        call(api.GET("/api/v1/collection", { signal })),
        call(api.GET("/api/v1/automation", { signal })),
        call(api.GET("/api/v1/career/background", { signal })),
      ]);
      signal.throwIfAborted();
      return {
        profile: person.data!,
        entries: jobs.data!,
        highlights: highlights.data!,
        wishes: preferences.data!,
        checks: matching.data!,
        list,
        collection,
        automation,
        text,
      };
    },
  });
}

export type Seen = NonNullable<ReturnType<typeof useReview>["data"]>;

/** Compare the enabled boards by identity, even when names and schedules match. */
function sameSites(
  { list, collection, checks }: Seen,
  start: Checks["before_start"],
) {
  const on = list.filter((site) => site.enabled);
  return (
    start &&
    start.reviewed?.digest === checks.before_start?.reviewed?.digest &&
    collection.version === start.collection_version &&
    on.length === Object.keys(start.sources).length &&
    on.every(({ id, version }) => start.sources[id] === version)
  );
}

/** Ignore activity such as the runner checking in. Only the reviewed choices count. */
function difference(seen: Seen, now: Seen) {
  if (
    !sameSites(seen, now.checks.before_start) ||
    !sameSites(now, seen.checks.before_start)
  )
    return "Your sites changed.";
  if (
    seen.checks.version !== now.checks.version ||
    seen.automation !== now.automation
  )
    return "Your job check settings changed.";
  if (seen.checks.waiting !== now.checks.waiting)
    return "The number of ads waiting changed.";
  // The query shares unchanged records between reads, including facts that stay here.
  if (
    seen.entries !== now.entries ||
    seen.highlights !== now.highlights ||
    seen.profile !== now.profile
  )
    return "Your profile changed.";
  if (
    seen.wishes !== now.wishes ||
    seen.text.person_version !== now.text.person_version
  )
    return "Your wishes or what goes with each ad changed.";
  return "";
}

/** Numbering can change when another line is added. Only the same words keep a tick. */
const words = (text: string) => text.replace(/^\d+ /, "");

type Ticks = Map<string, string>;

/** Looking again keeps the checked words, but never permission to start. */
export default function Review() {
  const [{ visit, ticks }, again] = useState<{ visit: number; ticks?: Ticks }>({
    visit: 0,
  });
  return (
    <Choices
      key={visit}
      previous={ticks}
      restart={(ticks) => again({ visit: visit + 1, ticks })}
    />
  );
}

/** One press permits exactly what was shown, or asks for another look. */
function Choices({
  previous,
  restart,
}: {
  previous?: Ticks;
  restart: (ticks?: Ticks) => void;
}) {
  const live = useMatching();
  const review = useReview(live);
  const update = useUpdateMatching();
  const { say } = useSlip();
  const [agreed, accept] = useState(false);
  const [open, show] = useState(false);
  const [all, showAll] = useState(false);
  const [picked, pick] = useState(() => firstAi()?.provider);
  const id = picked === "none" ? null : picked;
  const ai = useChoice(live.data!, live.isError, () => {}, id ?? "none");
  const [snapshot, hold] = useState<{
    seen: Seen;
    out: Set<string>;
    login?: Schema<"AIProgram">;
  }>();
  if (!snapshot && review.data && (!id || !ai.reading))
    hold({
      seen: review.data,
      out: new Set(
        [...review.data.text.lines, ...review.data.text.facts].flatMap(
          ({ id, text, goes }) =>
            id && (previous ? previous.get(id) !== words(text) : !goes)
              ? [id]
              : [],
        ),
      ),
      login: id && !ai.programs.isError ? ai.programs.data?.[id] : undefined,
    });
  if (!snapshot)
    return review.isError ? (
      <Trouble
        title="Could not read your choices"
        onRetry={() => restart(previous)}
      >
        Look again before you start.
      </Trouble>
    ) : (
      <Waiting>Reading your choices.</Waiting>
    );
  const { seen, login, out } = snapshot;
  const { checks, text, wishes, automation, collection } = seen;
  const start = checks.before_start;
  const sites = !!start?.reviewed || seen.list.some((site) => site.enabled);
  const described = wishes.sections.some(
    (s) => ["looking_for", "ruled_out"].includes(s.section) && s.items.length,
  );
  const unread = id && ai.programs.isError;
  const connected =
    !unread &&
    id &&
    login?.state === "signed_in" &&
    login.login_version &&
    reported(login.account);
  const may = connected && described;
  const busy = update.isPending || review.isFetching;
  const current = id && ai.programs.data?.[id];
  const changedLogin =
    id === "antigravity"
      ? login?.state !== current?.state ||
        login?.login_version !== current?.login_version
      : login !== current;
  const changed =
    (id === "antigravity" &&
    update.error instanceof ApiError &&
    update.error.code === "account_changed"
      ? DETAILS.antigravity.changed.what
      : update.error?.message) ||
    (live.isError || !review.data || review.isError
      ? "Chai could not read your choices again."
      : !sameSites(seen, start) || !sameSites(seen, live.data?.before_start)
        ? "Your sites changed."
        : checks.version !== live.data?.version
          ? "Your job check settings changed."
          : id && !unread && login && changedLogin
            ? id === "antigravity"
              ? DETAILS.antigravity.changed.what
              : "Your sign-in changed."
            : difference(seen, review.data));
  const program = id && PROGRAMS[id];
  const action = !may
    ? "Start looking"
    : sites
      ? "Start search and checks"
      : "Start job checks";

  /** Carry only lines that still have a tick to the next reading. */
  function reload() {
    const ticks: Ticks = new Map();
    for (const { id, text: line } of [...text.lines, ...text.facts])
      if (id && !out.has(id)) ticks.set(id, words(line));
    restart(ticks);
  }

  /** Recheck even the facts and wishes that search alone does not send. */
  async function begin() {
    const address = location.hash;
    const latest = await review.refetch();
    if (
      !latest.isSuccess ||
      difference(seen, latest.data) ||
      address !== location.hash
    )
      return;
    const saved = await update
      .mutateAsync({
        expected_version: checks.version,
        start,
        ...(may &&
          agreed &&
          id &&
          login && {
            enabled: true,
            allowed: true,
            provider: id,
            account: login.account,
            login_version: login.login_version,
            daily_limit: checks.daily_limit,
            agreed: { ...usesOf(checks, id), ...permission(text, out) },
          }),
      })
      .catch(() => null);
    if (!saved || address !== location.hash) return;
    forgetFirstAi();
    navigate(href("street"));
    say({
      text: may
        ? sites
          ? "Search and job checks started."
          : "Job checks started."
        : "Search started.",
      actions: [{ label: "Read jobs", run: () => navigate(href("jobs")) }],
    });
  }
  /** A failed sign-in check needs a fresh read of the harness itself. */
  function lookAgain() {
    if (id && !connected) ai.refresh(false, { onSuccess: reload });
    else reload();
  }

  const Trigger = agreed ? TextButton : Button;
  const preview = (
    <Trigger main={!agreed || undefined} onClick={() => show(true)}>
      See what goes
    </Trigger>
  );
  return (
    <>
      <h1 className="ch-sign" tabIndex={-1}>
        Before chai starts
      </h1>
      <Suspense fallback={<Waiting>Opening your choices.</Waiting>}>
        {open && id && (
          <WhatGoes
            now={checks}
            ai={ai}
            id={id}
            all={all}
            onAll={() => showAll(true)}
            onClose={() => show(false)}
            review={{
              text,
              out,
              tick(id, checked) {
                const next = new Set(out);
                if (checked) next.delete(id);
                else next.add(id);
                hold({ ...snapshot, out: next });
                accept(false);
              },
              accept() {
                accept(true);
                show(false);
              },
            }}
          />
        )}
        <Summary seen={seen}>
          {program && id ? (
            <>
              {connected ? (
                <>
                  <p>
                    {program.name} · {usesWords(id, usesOf(checks, id), login)}
                  </p>
                  <p>
                    <bdi>{reported(login.account)}</bdi>
                  </p>
                  {described ? (
                    <>
                      <p>
                        {program.name} tells you why a job may fit. For each
                        check, {program.company} gets the ad, your wishes,
                        languages, background and earlier decisions. Later edits
                        go too.
                      </p>
                      <p>
                        <strong>
                          Up to {plural(checks.daily_limit, "automatic check")}{" "}
                          in 24 hours
                        </strong>{" "}
                        on your plan.
                      </p>
                    </>
                  ) : (
                    <p>
                      Say what you want or rule out before you start job checks.
                    </p>
                  )}
                </>
              ) : (
                <p>
                  {unread
                    ? "Chai could not check your sign-in."
                    : login && login.state !== "signed_in"
                      ? problemOf(id, login.state).title + "."
                      : "Chai could not see your signed-in account."}{" "}
                  Job checks stay off.{" "}
                  {!unread &&
                    login?.state === "signed_out" &&
                    "Sign in there, then look again."}{" "}
                  {!changed && (
                    <Button onClick={lookAgain} busy={ai.looking && "Looking"}>
                      Look again
                    </Button>
                  )}
                </p>
              )}
              <div className="ch-acts">
                {may && agreed && !changed && !busy && preview}
                {!connected && (
                  <a
                    className="ch-link"
                    href={href("setup", {}, { step: "ai", from: "review" })}
                  >
                    Choose another harness
                  </a>
                )}
                <TextButton
                  disabled={busy}
                  onClick={() => {
                    keepFirstAi({ provider: "none", account: null });
                    pick("none");
                    accept(false);
                  }}
                >
                  Without AI
                </TextButton>
              </div>
            </>
          ) : (
            <p>
              Without AI, you decide which jobs fit. No ad goes to a harness for
              a check.{" "}
              <a
                className="ch-link"
                href={href("setup", {}, { step: "ai", from: "review" })}
              >
                Choose a harness
              </a>
            </p>
          )}
        </Summary>
        {changed && (
          <p role="alert">
            {changed}
            {!update.error && " Look again before you start."}
          </p>
        )}
        <div className="foot">
          <TextButton
            onClick={() => navigate(href("setup", {}, { step: "jobs" }))}
          >
            Back
          </TextButton>
          {changed ? (
            <Button main onClick={lookAgain} busy={ai.looking && "Looking"}>
              Look again
            </Button>
          ) : automation.paused ||
            automation.recovery ||
            !collection.enabled ? null : !sites && !checks.waiting ? (
            <a
              className="ch-btn main"
              href={href("setup", {}, { step: "jobs", from: "review" })}
            >
              Add a job or site
            </a>
          ) : !sites && !may ? (
            <a className="ch-btn main" href={href("jobs")}>
              Read in Jobs
            </a>
          ) : may && !agreed ? (
            preview
          ) : (
            <Held>
              <Button
                main
                autoFocus={agreed}
                busy={busy && "Starting"}
                onClick={begin}
              >
                {action}
              </Button>
            </Held>
          )}
        </div>
      </Suspense>
    </>
  );
}
