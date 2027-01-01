// Letting chai put a CV together: what is sent, how far it is, what came out.
import { useEffect } from "react";
import { keepPreviousData, skipToken, useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { afterRefusal } from "../../query/ai";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS, queryClient } from "../../query/query";
import { aiAsked } from "../../query/shell";
import { revisionRead, TOUCHES, type Application } from "../applications/data";

export type Run = Schema<"CVRun">;
/** Yes or no to texts of Profile, by what names their exact words. */
export type Answers = NonNullable<Schema<"CVWish">["in_short"]>;

/** chai ended while it was at it: nothing went wrong, and nothing runs. */
export const cutOff = ({ code }: Pick<Run, "code">) => code === "restarted";

/** The new CV that waits for a decision, also after a later try that gave none. */
export const waitingIn = (run: Run | null | undefined) =>
  run?.state === "review" ? run : (run?.waiting ?? null);

/** After a try that gave no PDF: the CV from before it is as it was. */
export const STILL_WAITS =
  "The new CV from before still waits: use it, or throw it away.";

/** How often a running one is asked how far it is. */
const STEP_MS = 2000;
export const runKey = (id: string) => ["applications", "cv", id];

/** What a confirmed write did to the new CV, said before the application is read again. */
export const nowWriting = (id: string, cv_writing: Application["cv_writing"]) =>
  queryClient.setQueryData<Application>(
    ["applications", "one", id],
    (app) => app && { ...app, cv_writing },
  );

/** Everything that would be sent, before the person allows it. */
export function usePreview(
  id: string,
  language: string | undefined,
  ask: string[],
  wish: string,
  in_short: Answers,
  look: Schema<"Look"> | undefined,
  with_photo: boolean | undefined,
) {
  return useQuery({
    queryKey: [
      "applications",
      "cv-preview",
      id,
      language,
      ask,
      wish,
      in_short,
      look,
      with_photo,
    ],
    // What is allowed must be what is shown: never an older one.
    gcTime: 0,
    refetchOnWindowFocus: false,
    placeholderData: keepPreviousData,
    queryFn: language
      ? ({ signal }) =>
          call(
            api.POST("/api/v1/applications/{application_id}/cv/preview", {
              params: { path: { application_id: id } },
              body: { ask, language, wish, in_short, look, with_photo },
              signal,
            }),
          )
      : skipToken,
  });
}

/** The CV that is being made, or the last one that was. */
export function useRun(id: string, enabled = true) {
  return useQuery<Run | null>({
    queryKey: runKey(id),
    enabled,
    refetchInterval: ({ state }) =>
      state.data?.state === "running" ? STEP_MS : state.data ? POLL_MS : false,
    queryFn: async ({ signal, client }) => {
      const run: Run | null = await call(
        api.GET("/api/v1/applications/{application_id}/cv", {
          params: { path: { application_id: id } },
          signal,
        }),
      );
      // A new CV and its paper come together, so that nothing on the desk grows after it.
      const waits = waitingIn(run);
      const paper = revisionRead(waits?.document_id);
      // Read again here, one that failed would take "Try again" away for a moment.
      const failed = client.getQueryState(paper.queryKey)?.status === "error";
      if (waits && !failed)
        await client.prefetchQuery({
          ...paper,
          staleTime: Infinity,
          retry: false,
        });
      return run;
    },
  });
}

/** The application and its place in the lists change with the CV run. */
export function useRefreshDesk(run: Run | null | undefined) {
  const state = run?.state;
  useEffect(() => {
    void afterRefusal(run?.code);
    if (state)
      void queryClient.invalidateQueries({
        queryKey: ["applications"],
        predicate: ({ queryKey }) => queryKey[1] !== "cv",
      });
  }, [state, run?.id, run?.code]);
}

/** Allow it once, and start. */
export function useStart(id: string) {
  return useApiMutation({
    // A refusal can mean that another model was chosen: that is read again too.
    touches: ["applications", "preparation"],
    onSuccess: aiAsked,
    mutationFn: (body: Schema<"CVStart">) =>
      call(
        api.POST("/api/v1/applications/{application_id}/cv", {
          params: { path: { application_id: id } },
          body,
        }),
      ),
  });
}

/** Stop it. `onStopped` runs before the desk is read again. */
export function useStop(id: string, onStopped: () => void) {
  return useApiMutation({
    onSuccess: (run) => {
      nowWriting(id, run.waiting ? "review" : null);
      onStopped();
    },
    touches: ["applications"],
    mutationFn: (run_id: string) =>
      call(
        api.POST("/api/v1/applications/{application_id}/cv/stop", {
          params: { path: { application_id: id } },
          body: { run_id },
        }),
      ),
  });
}

/** Print the saved draft again without asking AI. */
export function useReprint(id: string) {
  return useApiMutation({
    mutationKey: runKey(id),
    touches: TOUCHES,
    onSuccess: () => nowWriting(id, "running"),
    mutationFn: (body: Schema<"CVRunId">) =>
      call(
        api.POST("/api/v1/applications/{application_id}/cv/change", {
          params: { path: { application_id: id } },
          body,
        }),
      ),
  });
}
