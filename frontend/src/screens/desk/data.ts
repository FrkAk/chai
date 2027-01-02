// The reads and writes of the desk that no other page has.
import { createContext, useContext, useRef, useState } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { ApiError, api, call, onDevice, type Schema } from "../../api/client";
import { once, useApiMutation } from "../../query/mutation";
import { invalidate } from "../../query/query";
import { navigate, href } from "../../shell/router";
import { useSlip, type SlipWords } from "../../ui/Slip";
import { dayStart, isoDay } from "../../ui/format";
import {
  ChangedApplication,
  TOUCHES,
  readApplication,
  readRevision,
  useDeleteRevision,
  useUpdateApplication,
  useUpload,
  type Application,
  type Patch,
  type Revision,
} from "../applications/data";
import { sortRows, undoOf } from "../applications/list";
import { refusal, stageOf } from "../applications/words";
import { useApplications } from "../street/data";
import { sortFiles } from "./files";
import { KIND_LABEL, wordOf, type Kind } from "./papers";

/** The applications sent since the start of today, the first one first. */
export function useSentToday() {
  const day = isoDay();
  return useQuery({
    queryKey: ["applications", "list", { applied_since: day }],
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/applications", {
          params: { query: { applied_since: dayStart(day), limit: 200 } },
          signal,
        }),
      ),
    select: ({ items }) =>
      [...items].sort((a, b) => (a.applied_at! < b.applied_at! ? -1 : 1)),
  });
}

/**
 * Every desk there is, most urgent first: the open ones and the job taken.
 * Undefined until all of them are read.
 */
export function useDesks() {
  const { data } = useApplications();
  return (
    data &&
    sortRows(
      data.items.filter(
        ({ stage, outcome }) => stage !== "closed" || outcome === "accepted",
      ),
      "needs",
    )
  );
}

/** The other applications that are still open, once all of them are read. */
export const useOthers = (app: Application) =>
  useDesks()?.filter(({ id, stage }) => id !== app.id && stage !== "closed");

/** The second press of a double click can land on the next desk. */
export const justPressed = (at: number) => performance.now() - at < 500;

/** Only the application last read can say whether the desk may still stamp. */
export const canStamp = (app: Application) => stageOf(app) === "ready";

/** With an open form (`sheet`) its words can still be copied. */
export const movedAway = (sheet = true) =>
  sheet
    ? new ChangedApplication()
    : new ApiError(
        {
          message:
            "This application changed somewhere else, so it was not stamped.",
        },
        409,
      );

/** Never write through a sheet left open when another window sent the application. */
export async function readOpen(app: Application) {
  const stored = await readApplication(app.id);
  if (stored.version !== app.version) void invalidate(TOUCHES);
  if (stored.stage !== "shortlisted") throw new ChangedApplication();
  return stored;
}

/** One thing the employer asks for besides the papers. */
export type Requirement = Application["requirements"][number];

/** A change kept on this desk is already known to the person stamping it. */
export const SavedVersion = createContext<((version: number) => void) | null>(
  null,
);

/** Change an application, and say so in a slip that takes the change back. */
export function useChange(app: Application) {
  const update = useUpdateApplication();
  const saved = useContext(SavedVersion);
  const { say } = useSlip();
  /** Say why something did not happen, until it is put away. */
  const refuse = (error: unknown) =>
    say({ text: refusal(error), stays: "refused" });
  /** Send the change. It fails when it is refused. */
  const send = async (patch: Patch, version = app.version) => {
    const changed = await update.mutateAsync({ id: app.id, version, patch });
    saved?.(changed.version);
    return changed;
  };
  /** Send the whole list of what they ask for as it should be. */
  const sendAll = (requirements: Requirement[], version?: number) =>
    send({ requirements: requirements as Schema<"Requirement">[] }, version);
  /**
   * Put one into that list as it is by now. One that is there already is never
   * replaced. The answer is the one that is in the list then.
   */
  async function put(
    item: Requirement,
    { place = Infinity, suggested = false } = {},
  ) {
    const { requirements, version, stage } = await readApplication(app.id);
    if (suggested && stage !== "shortlisted") {
      void invalidate(TOUCHES);
      throw new ApiError(
        { message: "This application was sent or closed. Check its desk." },
        409,
      );
    }
    const there = requirements.find(
      ({ id, text }) => id === item.id || (suggested && text === item.text),
    );
    if (there) await invalidate(TOUCHES);
    else {
      const next = [...requirements];
      next.splice(place, 0, item);
      await sendAll(next, version);
    }
    if (suggested && there && there.text !== item.text)
      throw new ApiError({ message: "Item changed. Check your list." }, 409);
    return there ?? item;
  }
  /**
   * Say what happened. Undo sends `undo`, which is refused once somebody else
   * changed the application, or runs it, and `onUndone` opens the desk.
   */
  const told = (
    text: SlipWords["text"],
    changed: Application,
    undo: Patch | (() => Promise<unknown>) = undoOf(app, changed),
    onUndone = () => navigate(href("application", { id: changed.id })),
  ) =>
    say({
      text,
      actions: [
        {
          label: "Undo",
          undo: true,
          run: () =>
            void (
              typeof undo === "function" ? undo() : send(undo, changed.version)
            ).then(onUndone, refuse),
        },
      ],
    });
  return {
    busy: update.isPending,
    refuse,
    send,
    sendAll,
    put,
    told,
    /** Change it at once and say so, or say why not. */
    change: (
      patch: Patch,
      text: SlipWords["text"],
      undo?: Patch,
      onUndone?: () => void,
    ) =>
      void send(patch).then(
        (changed) => told(text, changed, undo, onUndone),
        refuse,
      ),
  };
}

/** A file on its way to an application, or why it did not get there. */
export function useAdding(
  app: Application,
  kind: Kind,
  previous: Revision | null,
) {
  const upload = useUpload();
  const remove = useDeleteRevision();
  const { say } = useSlip();
  const [adding, setAdding] = useState<File | null>(null);
  const [refused, setRefused] = useState<{ what: string; help: string } | null>(
    null,
  );
  // Which press is still wanted: Stop and a later file end the one before.
  const wanted = useRef(0);
  /** Check what came and add it as the next version. */
  function add(files: File[]) {
    const { pdf, source, no } = sortFiles(files);
    setRefused(no);
    if (!pdf) return;
    const mine = ++wanted.current;
    setAdding(pdf);
    // The promise, not the callbacks: with the last paper this desk gives way
    // to the one of a ready application.
    upload
      .mutateAsync({ applicationId: app.id, kind, pdf, source, previous })
      .then(
        async (added) => {
          if (mine === wanted.current)
            return say({ text: `Added the ${wordOf(kind)}.` });
          // Stopped while it was on its way: a version of its own goes again.
          if (added) {
            // A device may not delete it: the message below says where it is.
            if (onDevice) throw Error("at_computer");
            const { version } = await readRevision(added.id);
            await remove.mutateAsync({ id: added.id, version });
          }
        },
        (error) =>
          mine === wanted.current &&
          setRefused({
            what:
              error instanceof ApiError
                ? `${pdf.name} was not added.`
                : `Chai could not confirm that ${pdf.name} was added.`,
            help: refusal(error),
          }),
      )
      .catch(() =>
        say({
          text: `The ${KIND_LABEL[kind]} was added before it could be stopped. Look at its versions.`,
          stays: "refused",
        }),
      )
      .finally(() => mine === wanted.current && setAdding(null));
  }
  return {
    adding,
    refused,
    add,
    /** Leave it: what already came is thrown away. */
    stop: () => {
      wanted.current++;
      setAdding(null);
    },
  };
}

/** Write a note beside an application from `draft`, or change one. */
export function useNote(app: Application, draft: string) {
  return useApiMutation({
    touches: ["notes", "applications"],
    mutationFn: ({
      note,
      body,
    }: {
      note?: { id: string; version: number };
      body: string;
    }) =>
      note
        ? call(
            api.PATCH("/api/v1/notes/{note_id}", {
              params: { path: { note_id: note.id } },
              body: { body, expected_version: note.version },
            }),
          )
        : once(
            draft,
            (idempotency_key, pinned) =>
              call(
                api.POST("/api/v1/jobs/{job_id}/notes", {
                  params: { path: { job_id: app.job_id } },
                  body: {
                    application_id: app.id,
                    body,
                    pinned,
                    idempotency_key,
                  },
                }),
              ),
            // The first one is the note a list and an agent show.
            !app.pinned_note,
          ),
  });
}

/** Keep the text of an ad that chai could not read. */
export function usePasteAd(app: Application) {
  return useApiMutation({
    touches: ["jobs", ...TOUCHES],
    mutationFn: ({ posting, version }: { posting: string; version: number }) =>
      call(
        api.PATCH("/api/v1/jobs/{job_id}", {
          params: { path: { job_id: app.job_id } },
          body: { posting, expected_version: version },
        }),
      ),
  });
}

/** The lines that differ between a version of a paper and an older one. */
export function useWhatChanged(id: string, olderId: string) {
  return useQuery({
    queryKey: ["documents", "comparison", id, olderId],
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/documents/{document_id}/comparison", {
          params: { path: { document_id: id }, query: { other_id: olderId } },
          signal,
        }),
      ),
  });
}

/** Use a paper again, or a version chai has just put together. */
export function useUseVersion(
  options: { mutationKey?: QueryKey; onSuccess?: () => void } = {},
) {
  const client = useQueryClient();
  return useApiMutation({
    mutationKey: options.mutationKey,
    touches: TOUCHES,
    onSuccess: ({ id }) => {
      // Known at once, or the desk would show the version before for a moment.
      client.setQueriesData<{ items: Revision[] }>(
        { queryKey: ["documents", "list"] },
        (list) =>
          list && {
            ...list,
            items: list.items.map((paper) =>
              paper.id === id ? { ...paper, proposed: false } : paper,
            ),
          },
      );
      options.onSuccess?.();
    },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.POST("/api/v1/documents/{document_id}/use", {
          params: { path: { document_id: id } },
          body: { expected_version: version },
        }),
      ),
  });
}
