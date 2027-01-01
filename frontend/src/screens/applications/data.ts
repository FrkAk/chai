// The reads and writes of the list of applications and of one application,
// through the generated client. Keys start with the resource (src/query/query.ts); a
// write names what it touches and those queries are read again.
import { createContext } from "react";
import {
  keepPreviousData,
  queryOptions,
  useQuery,
} from "@tanstack/react-query";
import {
  ApiError,
  api,
  call,
  readRows,
  transfer,
  type Schema,
} from "../../api/client";
import { reserveUpload, sha256, upload } from "../../api/upload";
import type { operations } from "../../api/schema";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS, type Resource } from "../../query/query";
import { deadlineQuery, type Filters } from "./filters";
import type { Patch } from "./list";
import { NO_REPLY_DAYS, type ApplicationRow } from "./words";

export type { ApplicationRow, Patch };
export type Application = Schema<"Application">;
export type Revision = Schema<"Document">;
/** The stage read while a form still holds its old desk open. */
export const Moved = createContext<string | null>(null);
/** An old decision cannot be confirmed again on the same sheet. */
export class ChangedApplication extends ApiError {
  constructor() {
    super(
      {
        message:
          "This application changed somewhere else. Copy what you need. Close this sheet to see what changed. To try again, reopen it.",
      },
      409,
    );
  }
}

/** A revision read by itself, with what its PDF says. */
export type RevisionDetail = Schema<"DocumentDetail">;

/** The job of an application, as both list rows and records carry it. */
export function jobOf(app: { job: unknown }) {
  const job = (app.job ?? {}) as Record<string, unknown>;
  const text = (key: string) =>
    typeof job[key] === "string" ? (job[key] as string) : "";
  return {
    title: text("title") || "A job without a title",
    company: text("company"),
    location: text("location"),
    url: text("url"),
    employer_url: text("employer_url"),
    source: text("source"),
    posting: text("posting"),
  };
}

/** The writes of an application change these resources' reads. */
export const TOUCHES: Resource[] = [
  "applications",
  "documents",
  "stats",
  "jobs",
  "notes",
];

/** Rows read at a time; Show more reads the next ones. */
export const PAGE = 200;
type ListQuery = NonNullable<
  operations["applications_list"]["parameters"]["query"]
>;

/**
 * The first `limit` applications of a stage and its filters, read again
 * while the list is open. `shortlisted` leaves out the ready ones, which the
 * server counts in it.
 */
export function useApplicationList(params: Filters, limit = PAGE) {
  const query: ListQuery = {
    stage: params.stage === "all" ? undefined : params.stage,
    ready: params.stage === "shortlisted" ? false : undefined,
    q: params.q || undefined,
    outcome: (params.outcome || undefined) as ListQuery["outcome"],
    needs: params.waiting || undefined,
    sort: params.sort,
    priority: params.priority ? Number(params.priority) : undefined,
    source: params.source || undefined,
    ...deadlineQuery(params.deadline),
    limit,
  };
  const list = useQuery({
    queryKey: ["applications", "list", query],
    queryFn: ({ signal }) =>
      readRows(limit, (size, offset) =>
        call(
          api.GET("/api/v1/applications", {
            params: { query: { ...query, limit: size, offset } },
            signal,
          }),
        ),
      ),
    placeholderData: keepPreviousData,
    refetchInterval: POLL_MS,
  });
  const page = list.data;
  const items = page?.items ?? [];
  return {
    ...list,
    items,
    total: page?.total ?? 0,
    /** Rows the server has beyond the ones read. */
    more: Math.max(0, (page?.total ?? 0) - items.length),
    counts: page?.stage_counts,
    sources: page?.sources ?? [],
    noReplyDays: page?.no_reply?.days ?? NO_REPLY_DAYS,
  };
}

/** Every application that is ready to send, the next deadline first as on the street. */
export const useReadyQueue = () =>
  useQuery({
    queryKey: ["applications", "list", { stage: "ready", sort: "deadline" }],
    queryFn: ({ signal }) =>
      readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
        call(
          api.GET("/api/v1/applications", {
            params: {
              query: { stage: "ready", sort: "deadline", limit, offset },
            },
            signal,
          }),
        ),
      ),
    refetchInterval: POLL_MS,
  });

/** One application in full. */
export const readApplication = (id: string, signal?: AbortSignal) =>
  call(
    api.GET("/api/v1/applications/{application_id}", {
      params: { path: { application_id: id } },
      signal,
    }),
  );

export function useApplication(id: string) {
  return useQuery({
    queryKey: ["applications", "one", id],
    enabled: !!id,
    queryFn: ({ signal }) => readApplication(id, signal),
    refetchInterval: POLL_MS,
  });
}

/** How many applications there are, by stage, whatever the list shows. */
export const useStageCounts = (enabled: boolean) =>
  useQuery({
    queryKey: ["applications", "count", { stages: true }],
    enabled,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/applications", {
            params: { query: { limit: 1 } },
            signal,
          }),
        )
      ).stage_counts,
  });

export type Period = "90d" | "12m" | "all";
export function useStats(period: Period) {
  return useQuery({
    queryKey: ["stats", period],
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/stats", { params: { query: { period } }, signal })),
  });
}

/** Only a desk looking back at sending needs the file dates of earlier revisions. */
const readRevisions = (
  applicationId: string,
  signal?: AbortSignal,
  withFiles = false,
) =>
  call(
    api.GET("/api/v1/documents", {
      params: {
        query: {
          application_id: applicationId,
          summary: !withFiles,
          limit: 200,
        },
      },
      signal,
    }),
  );

/** The versions to browse on one desk. */
export function useRevisions(applicationId: string, withFiles = false) {
  return useQuery({
    queryKey: ["documents", "list", applicationId, withFiles],
    enabled: !!applicationId,
    queryFn: ({ signal }) => readRevisions(applicationId, signal, withFiles),
  });
}

/** One revision with its files and readable text. */
export const readRevision = (id: string, signal?: AbortSignal) =>
  call(
    api.GET("/api/v1/documents/{document_id}", {
      params: { path: { document_id: id } },
      signal,
    }),
  );

/** The read of one revision, also made before a page asks for it. */
export const revisionRead = (id: string | null | undefined) =>
  queryOptions({
    queryKey: ["documents", "one", id],
    queryFn: ({ signal }) => readRevision(id!, signal),
  });

/** One revision, kept fresh for a page. */
export const useRevision = (id: string | null | undefined) =>
  useQuery({ ...revisionRead(id), enabled: !!id });

/** The notes and the whole history of an application. */
export const readTimeline = (applicationId: string, signal?: AbortSignal) =>
  readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
    call(
      api.GET("/api/v1/applications/{application_id}/timeline", {
        params: {
          path: { application_id: applicationId },
          query: { limit, offset },
        },
        signal,
      }),
    ),
  );

export function useTimeline(applicationId: string, enabled = true) {
  return useQuery({
    queryKey: ["applications", "timeline", applicationId],
    enabled,
    queryFn: ({ signal }) => readTimeline(applicationId, signal),
  });
}

/** One application changed: its stage, a reply, its plan or its requirements. */
export function patchApplication(id: string, version: number, patch: Patch) {
  return call(
    api.PATCH("/api/v1/applications/{application_id}", {
      params: { path: { application_id: id } },
      body: { ...patch, expected_version: version },
    }),
  );
}

export function useUpdateApplication() {
  return useApiMutation({
    touches: TOUCHES,
    mutationFn: ({
      id,
      version,
      patch,
    }: {
      id: string;
      version: number;
      patch: Patch;
    }) => patchApplication(id, version, patch),
  });
}

export function useDeleteApplication() {
  return useApiMutation({
    touches: TOUCHES,
    networkMode: "always",
    drops: ({ id }) => [
      ["applications", "one", id],
      ["applications", "timeline", id],
      ["documents", "list", id],
    ],
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE("/api/v1/applications/{application_id}", {
          params: {
            path: { application_id: id },
            query: { expected_version: version },
          },
        }),
      ),
  });
}

/** Remove a revision with its files. */
const deleteRevision = (id: string, version: number, proposedOnly?: boolean) =>
  call(
    api.DELETE("/api/v1/documents/{document_id}", {
      params: {
        path: { document_id: id },
        query: { expected_version: version, proposed_only: proposedOnly },
      },
    }),
  );

/** A review may discard only a revision that is still proposed. */
export function useDeleteRevision({
  proposedOnly = false,
  onSuccess,
}: { proposedOnly?: boolean; onSuccess?: () => void } = {}) {
  return useApiMutation({
    onSuccess,
    touches: TOUCHES,
    drops: ({ id }) => [
      ["documents", "one", id],
      ["documents", "comparison", id],
    ],
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      deleteRevision(id, version, proposedOnly).then((result) =>
        result?.cleanup_pending
          ? " Chai will clear the old files from disk when it can."
          : "",
      ),
  });
}

async function spec(file: File) {
  const digest = await sha256(file);
  return {
    name: file.name,
    size: file.size,
    ...(digest && { sha256: digest }),
  };
}
/**
 * Give a revision its files with `send`. When that fails they may have come
 * all the same, which only the stored revision tells. One that was made for
 * them (`made`) and has no PDF goes again: it would replace a complete one.
 */
async function fill(id: string, made: boolean, send: () => Promise<unknown>) {
  try {
    await send();
  } catch (error) {
    const stored = await readRevision(id).catch(() => {
      throw error;
    });
    if (stored.complete) return;
    // The next file completes or replaces one that stays. The desk offers to
    // remove it if it replaced one.
    if (made) await deleteRevision(id, stored.version).catch(() => undefined);
    throw error instanceof ApiError
      ? error
      : new ApiError({ message: "The connection broke off. Try again." }, 0);
  }
}

interface Upload {
  applicationId: string;
  kind: "cv" | "letter";
  pdf: File;
  source?: File | null;
  /** A copy must still be going to the desk the person picked. */
  destination?: { app: ApplicationRow; papers: Revision[] };
  /** The revision this one replaces. */
  previous?: Pick<Revision, "id" | "complete" | "text_from"> | null;
}

/**
 * Upload a CV or letter: a new revision with its PDF and an optional .tex
 * source (source first, the PDF names it). An incomplete current revision
 * (no PDF yet) receives its PDF instead of being replaced, unless it has a
 * source: this PDF is not made from it. Returns the new revision, if one was
 * made.
 */
export function useUpload() {
  return useApiMutation({
    touches: TOUCHES,
    mutationFn: async ({
      applicationId,
      kind,
      pdf,
      source,
      previous,
      destination,
    }: Upload) => {
      const empty =
        previous &&
        !previous.complete &&
        previous.text_from !== "tex" &&
        !source
          ? previous
          : null;
      const grant = empty
        ? await reserveUpload("document", empty.id, pdf)
        : null;
      const pdfSpec = grant ? undefined : await spec(pdf);
      const sourceSpec = source ? await spec(source) : null;
      // Hashing, reserving and reading the papers can all take time. Read the status last.
      if (destination) {
        const { items } = await readRevisions(applicationId);
        const app = await readApplication(applicationId);
        if (
          app.stage !== "shortlisted" ||
          app.version !== destination.app.version ||
          app.documents_count !== destination.app.documents_count ||
          items.length !== destination.papers.length ||
          items.some(
            ({ id, version }, i) =>
              destination.papers[i].id !== id ||
              destination.papers[i].version !== version,
          )
        )
          throw new ApiError(
            {
              message:
                "That application changed somewhere else. Choose it again to copy your CV.",
            },
            409,
          );
      }
      if (empty && grant) {
        await fill(empty.id, false, () => transfer(grant, pdf));
        return null;
      }
      const created = await call(
        api.POST("/api/v1/documents", {
          body: {
            application_id: applicationId,
            kind,
            title: kind === "cv" ? "CV" : "Letter",
            note: "",
            previous_id: previous?.id ?? null,
            pdf: pdfSpec,
            ...(sourceSpec?.sha256 ? { source_file: sourceSpec } : {}),
          },
        }),
      );
      await fill(created.id, true, async () => {
        let built: string | undefined;
        if (source) {
          const stored: Schema<"WorkspaceFile"> = created.uploads?.source
            ? await (await transfer(created.uploads.source, source)).json()
            : await upload("document", created.id, source);
          built = stored.sha256;
        }
        if (created.uploads?.pdf && (!source || sourceSpec?.sha256))
          await transfer(created.uploads.pdf, pdf);
        else await upload("document", created.id, pdf, built);
      });
      return created;
    },
  });
}
