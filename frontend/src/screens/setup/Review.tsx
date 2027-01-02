import { useIsMutating, useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useId, useState } from "react";
import { api, call, onDevice } from "../../api/client";
import { asksForHarness } from "../../query/ai";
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
  PROGRAMS,
  problemOf,
  reported,
  usesOf,
  usesWords,
} from "../ai/programs";
import { usePress } from "../ai/useHarness";
import { Held } from "../settings/AiParts";
import { WhatGoes } from "../settings/CheckNew";
import { useUpdateMatching } from "../settings/queries";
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
      ] = await Promise.all([
        profile.refetch(fresh),
        entries.refetch(fresh),
        lines.refetch(fresh),
        wishes.refetch(fresh),
        checks.refetch(fresh),
        sites(signal),
        call(api.GET("/api/v1/collection", { signal })),
        call(api.GET("/api/v1/automation", { signal })),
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
  // The query shares unchanged records between reads.
  if (seen.wishes !== now.wishes) return "Your wishes changed.";
  return "";
}

/** Looking again reads every choice anew. */
export default function Review() {
  const [visit, again] = useState(0);
  return <Choices key={visit} restart={() => again(visit + 1)} />;
}

/** One press starts the search, and the job checks with it if a harness was chosen. */
function Choices({ restart }: { restart: () => void }) {
  const live = useMatching();
  const review = useReview(live);
  const update = useUpdateMatching();
  const { say } = useSlip();
  const [open, show] = useState(false);
  // A device starts the search. The harness of the checks is chosen at the computer.
  const [picked, pick] = useState(() =>
    onDevice ? "none" : firstAi()?.provider,
  );
  const id = picked === "none" ? null : picked;
  const ai = useChoice(live.data!, live.isError, () => {}, id ?? "none");
  const [seen, hold] = useState<Seen>();
  if (!seen && review.data && (!id || ai.programs.isFetched)) hold(review.data);
  const program = id ? ai.programs.data?.[id] : undefined;
  const press = usePress(
    { provider: id || "claude", program, check: ai.check },
    begin,
    () => {},
  );
  if (!seen)
    return review.isError ? (
      <Trouble title="Could not read your choices" onRetry={restart}>
        Look again before you start.
      </Trouble>
    ) : (
      <Waiting>Reading your choices.</Waiting>
    );
  const { checks, wishes, automation, collection } = seen;
  const start = checks.before_start;
  const sites = !!start?.reviewed || seen.list.some((site) => site.enabled);
  const described = wishes.sections.some(
    (s) => ["looking_for", "ruled_out"].includes(s.section) && s.items.length,
  );
  const unread = id && ai.programs.isError;
  const connected =
    !unread && program?.state === "signed_in" && reported(program.account);
  const may = connected && described;
  const busy = update.isPending || review.isFetching;
  const changed =
    (!asksForHarness(update.error) && update.error?.message) ||
    (live.isError || !review.data || review.isError
      ? "Chai could not read your choices again."
      : !sameSites(seen, start) || !sameSites(seen, live.data?.before_start)
        ? "Your sites changed."
        : checks.version !== live.data?.version
          ? "Your job check settings changed."
          : difference(seen, review.data));
  const named = id && PROGRAMS[id];
  const action = !may
    ? "Start looking"
    : sites
      ? "Start search and checks"
      : "Start job checks";

  /** Recheck the sites and wishes the person saw, then start. */
  async function begin() {
    const address = location.hash;
    const latest = await review.refetch();
    if (
      !seen ||
      !latest.isSuccess ||
      // Another look ends this read, which then gives the old answers as its own.
      latest.dataUpdatedAt === review.dataUpdatedAt ||
      difference(seen, latest.data) ||
      address !== location.hash
    )
      return;
    await update.mutateAsync({
      expected_version: checks.version,
      start,
      ...(may && id && { enabled: true, provider: id }),
    });
    if (address !== location.hash) return;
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
    if (id && !connected) ai.refresh(false, { onSuccess: restart });
    else restart();
  }

  return (
    <>
      <h1 className="ch-sign" tabIndex={-1}>
        Before chai starts
      </h1>
      <Suspense fallback={<Waiting>Opening your choices.</Waiting>}>
        {open && id && (
          <WhatGoes
            id={id}
            account={ai.account}
            program={program}
            data={live.data!}
            from="review"
            onSaved={restart}
            onClose={() => show(false)}
          />
        )}
        <Summary seen={seen}>
          {named && id ? (
            <>
              {connected ? (
                <>
                  <p>
                    {named.name} · {usesWords(id, usesOf(checks, id), program)}
                  </p>
                  <p>
                    <bdi>{reported(program.account)}</bdi>
                  </p>
                  {described ? (
                    <>
                      <p>
                        {named.name} tells you why a job may fit. For each
                        check, {named.company} gets the ad, your wishes,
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
                      <p>
                        An ad can rule you out by work permit or pay. Add them
                        in{" "}
                        <a
                          className="ch-link"
                          href={href("writing", {}, { from: "review" })}
                        >
                          Facts about me
                        </a>
                        , then tick them under <strong>See what goes</strong>.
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
                    : program && program.state !== "signed_in"
                      ? problemOf(id, program.state).title + "."
                      : "Chai could not see your signed-in account."}{" "}
                  Job checks stay off.{" "}
                  {!unread &&
                    program?.state === "signed_out" &&
                    "Sign in there, then look again."}{" "}
                  {!changed && (
                    <Button
                      disabled={busy}
                      onClick={lookAgain}
                      busy={ai.looking && "Looking"}
                    >
                      Look again
                    </Button>
                  )}
                </p>
              )}
              <div className="ch-acts">
                {may && !changed && (
                  <TextButton disabled={busy} onClick={() => show(true)}>
                    See what goes
                  </TextButton>
                )}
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
              {onDevice ? (
                "You can turn on job checks on the computer chai runs on."
              ) : (
                <a
                  className="ch-link"
                  href={href("setup", {}, { step: "ai", from: "review" })}
                >
                  Choose a harness
                </a>
              )}
            </p>
          )}
        </Summary>
        {changed && (
          <p role="alert">
            {changed}
            {!update.error && " Look again before you start."}
          </p>
        )}
        {(!changed && press.question) || (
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
            ) : (
              <Held>
                <Button
                  main
                  busy={ai.looking ? "Looking" : busy && "Starting"}
                  onClick={() =>
                    may ? press.press() : void begin().catch(() => {})
                  }
                >
                  {action}
                </Button>
              </Held>
            )}
          </div>
        )}
      </Suspense>
    </>
  );
}
