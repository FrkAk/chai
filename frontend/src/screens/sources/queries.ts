// The reads and writes of Where jobs come from, over the generated client.
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  useQuery,
  type MutationKey,
  type UseQueryResult,
} from "@tanstack/react-query";
import { api, ApiError, call, type Schema } from "../../api/client";
import { useCollection } from "../../query/collection";
import { once, useApiMutation } from "../../query/mutation";
import { invalidate, POLL_MS, queryClient } from "../../query/query";
import { isOffline } from "../../ui/Frame";
import { useAutomation, useProviders } from "../settings/gate";
import {
  applySources,
  hasText,
  placesOf,
  withText,
  type Place,
  type SourceView,
} from "./model";
import { waits, type Gate } from "./waiting";
import { useStartNotice } from "./StartNotice";

export const sourceKeys = {
  list: ["sources", "list"] as const,
  schemas: ["sources", "schemas"] as const,
  checks: ["collection", "runs", "recent"] as const,
  checksOf: (id: string) => ["collection", "runs", "of", id] as const,
  review: ["sources", "review"] as const,
};

/** The first page and its total, including when a later refresh fails. */
export function useSources() {
  return useQuery({
    queryKey: sourceKeys.list,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/sources", {
          params: { query: { limit: 500 } },
          signal,
        }),
      ),
    refetchInterval: POLL_MS,
  });
}

/** Read the sources and their checks again. */
export const readAgain = () => invalidate(TOUCHES);

/** A source as the list has it now, read outside of a render. */
export const sourceNow = (id: string) =>
  queryClient
    .getQueryData<Schema<"SourcePage">>(sourceKeys.list)
    ?.items.find((source) => source.id === id);

/** The labels of the source kinds ("Greenhouse"), by kind. */
export function useKindLabels(): Record<string, string> {
  const query = useSchemas();
  return {
    career_ops: "career-ops",
    ...Object.fromEntries(
      (query.data?.items ?? []).map((item) => [
        String(item.kind),
        String(item.label),
      ]),
    ),
  };
}

/** What the terms of each job site allow, and the sites never contacted. */
export function useSiteTerms() {
  return useSchemas().data?.terms ?? [];
}

/** The source kinds and the terms of the job sites, read once. */
function useSchemas() {
  return useQuery({
    queryKey: sourceKeys.schemas,
    staleTime: Infinity,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/sources/schemas", { signal })),
  });
}

/** The last 20 checks, newest first. */
export function useRecentChecks(enabled: boolean) {
  return useQuery({
    queryKey: sourceKeys.checks,
    enabled,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/collection/runs", {
            params: { query: { limit: 20 } },
            signal,
          }),
        )
      ).items,
    refetchInterval: POLL_MS,
  });
}

/** How many checks of one source its sheet shows. */
const CHECKS_OF_ONE = 3;

/** The last checks of one source, newest first. */
export function useChecksOf(id: string) {
  return useQuery({
    queryKey: sourceKeys.checksOf(id),
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/collection/runs", {
            params: { query: { source_id: id, limit: CHECKS_OF_ONE } },
            signal,
          }),
        )
      ).items,
    refetchInterval: POLL_MS,
  });
}

export const TOUCHES = ["sources", "collection", "tasks", "matching"] as const;
/** Sent now or not at all: a change never waits for a connection. */
const AT_ONCE = {
  touches: TOUCHES,
  networkMode: "always",
} as const;

/** Check one source now, outside its schedule. */
export function useCheckNow() {
  return useApiMutation({
    ...AT_ONCE,
    mutationFn: (source: Pick<SourceView, "id" | "version">) =>
      call(
        api.POST("/api/v1/sources/{source_id}/run", {
          params: { path: { source_id: source.id } },
          body: { expected_version: source.version },
        }),
      ),
  });
}

type Write = { mutationKey: MutationKey };

/** Whether a write is in flight, read from the cache before a button can disable. */
export const inFlight = (write: Write) => queryClient.isMutating(write) > 0;

/** The same for a screen: pending across navigation, until the final refresh. */
export const useInFlight = (write: Write) =>
  useSyncExternalStore(queryClient.getMutationCache().subscribe, () =>
    inFlight(write),
  );

const bulk = { mutationKey: ["sources", "bulk"] };

/** Says what became of a change; `refused` when it was not, or not fully, done. */
export type Tell = (message: ReactNode, refused?: boolean) => void;

/** Never queue an owner request on reconnect or lose its result on navigation. */
export function useSourcesBulk(tell: Tell) {
  const pending = useInFlight(bulk);
  const mutation = useApiMutation({
    ...bulk,
    touches: TOUCHES,
    networkMode: "always",
    mutationFn: (selection: Parameters<typeof applySources>[0]) =>
      applySources(
        selection,
        (body) =>
          call(
            api.POST("/api/v1/sources/bulk", {
              body,
              signal: AbortSignal.timeout(180_000),
            }),
          ),
        isOffline,
      ),
    onSuccess: ({ message, tone }) => tell(message, tone === "error"),
  });
  return {
    pending,
    /** Capture versions before the first asynchronous step. */
    run(sources: SourceView[], minutes?: number) {
      if (!sources.length || inFlight(bulk)) return;
      mutation.mutate({
        items: sources.map(({ id, version }) => ({
          id,
          expected_version: version,
        })),
        minutes,
      });
    },
  };
}

/** Pause or resume one source. */
export function useSetEnabled() {
  return useApiMutation({
    ...AT_ONCE,
    mutationFn: ({
      source,
      enabled,
    }: {
      source: Pick<SourceView, "id" | "version">;
      enabled: boolean;
    }) =>
      call(
        api.PATCH("/api/v1/sources/{source_id}", {
          params: { path: { source_id: source.id } },
          body: { expected_version: source.version, enabled },
        }),
      ),
  });
}

/** Delete a source for good; the jobs it found stay. */
export function useDeleteSource() {
  return useApiMutation({
    ...AT_ONCE,
    mutationFn: (source: Pick<SourceView, "id" | "version">) =>
      call(
        api.DELETE("/api/v1/sources/{source_id}", {
          params: {
            path: { source_id: source.id },
            query: { expected_version: source.version },
          },
        }),
      ),
  });
}

/** A new source, and the draft it comes from. */
type NewSource = Schema<"SourceCreate"> & { draft: string };
/** Add a source. */
export function useCreateSource() {
  return useApiMutation({
    touches: TOUCHES,
    mutationFn: ({ draft, ...body }: NewSource) =>
      once(draft, (idempotency_key) =>
        call(
          api.POST("/api/v1/sources", { body: { ...body, idempotency_key } }),
        ),
      ),
  });
}

/** Save a source's settings against the version the form was opened on. */
export function useUpdateSource() {
  return useApiMutation({
    touches: TOUCHES,
    mutationFn: ({ id, ...body }: Schema<"SourcePatch"> & { id: string }) =>
      call(
        api.PATCH("/api/v1/sources/{source_id}", {
          params: { path: { source_id: id } },
          body,
        }),
      ),
  });
}

const sitemap = { mutationKey: ["sources", "sitemap"] };

/** One owner test, never queued for reconnect. */
export function useSitemapPreview() {
  // Edits detach the result, but the request still counts after reopening.
  const pending = useInFlight(sitemap);
  const preview = useApiMutation({
    ...sitemap,
    touches: ["providers"],
    networkMode: "always",
    mutationFn: (body: Schema<"SitemapTest">) =>
      call(
        api.POST("/api/v1/sources/sitemap/preview", {
          body,
          // Allow five provider requests and normal spacing before giving up locally.
          signal: AbortSignal.timeout(180_000),
        }),
      ),
  });
  return {
    ...preview,
    pending,
    run(body: Schema<"SitemapTest">) {
      if (!inFlight(sitemap)) preview.mutate(body);
    },
  };
}

/** Ask the sites once, through the shared request gate; nothing is saved. */
function usePreview() {
  return useApiMutation({
    touches: ["providers"],
    mutationFn: (body: Schema<"SourceTest">) =>
      call(api.POST("/api/v1/sources/preview", { body })),
  });
}

type Test = Omit<Schema<"SourceTest">, "details" | "only" | "filters"> & {
  filters: Schema<"Filters">;
};
type TestResult = Schema<"SourcePreviewResult"> & {
  kind: Schema<"SourceTest">["kind"];
  url: string;
  config: Record<string, unknown>;
  automatic_collection?: boolean;
  /** The filters it was asked with. */
  filters: Test["filters"];
  /** Its places, and those that were chosen before. */
  where: Place[];
};
type TestPhase = "idle" | "listing" | "details" | "done";

type TestState = {
  phase: TestPhase;
  result: TestResult | null;
  error: string;
  /** Whether the error is about the address: it stays until the address changes. */
  badAddress: boolean;
  /** The size error already explains how to add one job. */
  tooLarge?: boolean;
  /** The site refuses programs. */
  refused: boolean;
  /** The site gave no answer at all, twice in a row at the same address. */
  silent: boolean;
  /** While the text arrives: how many postings have it, of how many. */
  fetched: number;
  fetching: number;
  /** The jobs in the places ticked last could not be counted. */
  uncounted: boolean;
};

const IDLE: TestState = {
  phase: "idle",
  result: null,
  error: "",
  badAddress: false,
  refused: false,
  silent: false,
  fetched: 0,
  fetching: 0,
  uncounted: false,
};

/** Why a test got no answer, and whether the address or the site is at fault. */
function failed(error: unknown) {
  if (!(error instanceof ApiError))
    return {
      ...IDLE,
      error: error instanceof Error ? error.message : "The test failed.",
    };
  const { http_status = 0, next_run_at: until } = (error.details ?? {}) as {
    http_status?: number;
    next_run_at?: string | null;
  };
  return {
    ...IDLE,
    error: until ? waits(until, "this site") : error.message,
    badAddress:
      // Without internet no site is found either.
      (error.status === 422 && error.code !== "unreachable_url") ||
      [404, 410].includes(http_status),
    tooLarge: error.code === "source_too_large",
    refused: [401, 403, 999].includes(http_status),
    // The same code with 503 is an answer that chai could not read.
    silent: error.code === "source_unavailable" && error.status === 502,
  };
}

const refused = (result: Pick<TestResult, "diagnostics">) =>
  (result.diagnostics ?? []).some(
    (item) => item.state === "deferred" || item.state === "error",
  );

/** An answer to a test, and what it was asked with. */
const listOf = (
  answer: Schema<"SourcePreviewResult">,
  { filters }: Test,
  before?: Place[],
) => ({ ...answer, filters, where: placesOf(answer, before) }) as TestResult;

/** The kinds whose one answer has every text already. */
const IN_ONE = ["sites", "rss", "hnhiring", "arbeitnow"];

/**
 * Test a source in steps: the company's whole list first (its titles and
 * places show at once), then the posting text of the first few, one at a time,
 * so that the page counts them. A search, a feed, HN or Arbeitnow answers in
 * one step. Every step goes through the shared request gate; nothing is saved.
 */
export function useSourceTest() {
  const preview = usePreview();
  const asked = useRef(0);
  const counted = useRef(0);
  /** What the list on the screen was asked with. */
  const listed = useRef<Test>(null);
  /** The address whose site gave no answer the last time. */
  const silentAt = useRef("");
  const [state, setState] = useState<TestState>(IDLE);
  // Leaving the form asks the site nothing more.
  useEffect(
    () => () => {
      asked.current += 1;
    },
    [],
  );

  /** One question: the whole list, or the text of the postings in `only`. */
  const ask = (body: Test, only?: string[]) =>
    preview.mutateAsync({ ...body, details: true, only });

  /** The jobs of a company in these places, or null if nobody can say it now. */
  const count = async (body: Test) => {
    const answer = await ask(body, []).catch(() => null);
    return answer && !refused(answer) ? answer : null;
  };

  /**
   * Look there. If nobody has chosen places at this company yet, `tick` gets
   * the person's own, at the moment they show on the page.
   */
  async function run(body: Test, tick: (places: string[]) => void) {
    const question = ++asked.current;
    const current = () => asked.current === question;
    const inOne = IN_ONE.includes(body.kind);
    setState({ ...IDLE, phase: "listing" });
    try {
      // No text yet, but with all that says where the jobs are.
      const only = inOne ? undefined : [];
      let result = listOf(await ask(body, only), body);
      if (!current()) return;
      silentAt.current = "";
      // The board the first step found, so that a careers page is opened once.
      const { kind, url, config } = result;
      let found = { ...body, kind, url, config };
      const yours = result.where.filter((place) => place.yours);
      let uncounted = false;
      if (
        !body.filters.circles &&
        !body.filters.locations &&
        result.where.length > 1 &&
        yours.length
      ) {
        const locations = yours.map(({ text }) => text);
        found = { ...found, filters: { ...body.filters, locations } };
        const answer = await count(found);
        if (!current()) return;
        if (answer) result = listOf(answer, found, result.where);
        uncounted = !answer;
        tick(locations);
      }
      listed.current = found;
      const waiting =
        inOne || uncounted
          ? []
          : result.items.filter((item) => !hasText(item) && item.source_key);
      setState({
        ...IDLE,
        phase: "details",
        result,
        uncounted,
        fetching: waiting.length,
      });
      for (const item of waiting) {
        const answer = await ask(found, [String(item.source_key)]);
        if (!current()) return;
        setState((now) => ({
          ...now,
          fetched: now.fetched + 1,
          result: withText(now.result!, answer),
        }));
        // A refusal keeps the titles the list gave and stops asking.
        if (refused(answer)) break;
      }
      setState((now) => ({ ...now, phase: "done" }));
    } catch (error) {
      if (!current()) return;
      const why = failed(error);
      const again = why.silent && silentAt.current === body.url;
      silentAt.current = why.silent ? body.url : "";
      setState(({ result, uncounted }) => ({
        ...why,
        phase: "done",
        result,
        uncounted,
        silent: again,
      }));
    }
  }

  /**
   * Count again with other places, without a second look at the site. What is
   * on the screen stays until the answer is there, and only the last one counts.
   */
  async function narrow(locations: string[]) {
    const question = asked.current;
    const last = ++counted.current;
    const { filters, ...found } = listed.current!;
    const body = { ...found, filters: { ...filters, circles: [], locations } };
    const answer = await count(body);
    if (asked.current !== question || counted.current !== last) return;
    setState((now) =>
      answer
        ? {
            ...now,
            uncounted: false,
            result: listOf(answer, body, now.result!.where),
          }
        : { ...now, uncounted: true },
    );
  }

  return {
    ...state,
    run,
    narrow,
    reset: () => {
      asked.current += 1;
      setState(IDLE);
    },
  };
}

/**
 * What can hold a queued check, read while a screen has one to explain.
 * `unread`: a read failed, so a check can be held without a known reason.
 */
export function useGate(enabled: boolean): Gate & {
  pending: boolean;
  unread: boolean;
  reads: UseQueryResult<unknown>[];
} {
  const collection = useCollection();
  const providers = useProviders(enabled, POLL_MS);
  const automation = useAutomation(enabled);
  const reads = [collection, providers, automation];
  return {
    collection: collection.data,
    providers: providers.data,
    automation: automation.data,
    reads,
    pending: reads.some((read) => read.isPending),
    unread: reads.some((read) => read.isError),
  };
}

/** The switch of every automatic check, independent of the loaded sources. */
export function useCollectionSwitch(tell: Tell) {
  const start = useStartNotice();
  const collection = useCollection();
  const change = useApiMutation({
    ...AT_ONCE,
    mutationFn: (body: Schema<"CollectionWrite">) =>
      call(api.PATCH("/api/v1/collection", { body })),
  });
  const on = collection.isSuccess ? collection.data.enabled : undefined;
  return {
    on,
    unread: collection.isError,
    pending: change.isPending,
    next: collection.data?.next_run_at,
    hasEnabledSources: !!collection.data?.enabled_sources,
    toggle() {
      if (!collection.isSuccess) return;
      change.mutate(
        { enabled: !on, expected_version: collection.data.version },
        {
          onSuccess: () =>
            tell(
              on
                ? "All checks are paused. You can still check a source yourself."
                : (start ?? "Chai looks for jobs by itself again."),
            ),
          onError: (error) => tell(error.message, true),
        },
      );
    },
  };
}

/** Stop a check in progress; the jobs it already found stay. */
export function useStopCheck() {
  return useApiMutation({
    ...AT_ONCE,
    mutationFn: (id: string) =>
      call(
        api.POST("/api/v1/collection/runs/{run_id}/cancel", {
          params: { path: { run_id: id } },
        }),
      ),
  });
}

/** Queue the failed parts of a check again. */
export function useRetryCheck() {
  return useApiMutation({
    ...AT_ONCE,
    mutationFn: async (taskIds: string[]) => {
      for (const task_id of taskIds)
        await call(
          api.POST("/api/v1/tasks/{task_id}/retry", {
            params: { path: { task_id } },
          }),
        );
    },
  });
}
