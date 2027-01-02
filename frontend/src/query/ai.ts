// The AI programs on this computer, and the model each one works with.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call, type Schema } from "../api/client";
import { queryClient } from "./query";
import { useApiMutation } from "./mutation";

export const programsKey = ["ai", "programs"] as const;

const readAi = (refresh: boolean, signal: AbortSignal) =>
  call(api.GET("/api/v1/ai", { params: { query: { refresh } }, signal }));

/** The harnesses on the computer chai runs on, and who is signed in. */
export function useAi(enabled: boolean) {
  return useQuery({
    enabled,
    queryKey: programsKey,
    // The service answers from its own memory for as long.
    staleTime: 30_000,
    queryFn: ({ signal }) => readAi(false, signal),
  });
}

/** The model and the effort of each program for all but the job checks. */
export function usePreparation() {
  return useQuery({
    queryKey: ["preparation", "choice"],
    queryFn: ({ signal }) => call(api.GET("/api/v1/preparation", { signal })),
  });
}

export function useUpdatePreparation() {
  return useApiMutation({
    touches: ["preparation", "profiles"],
    mutationFn: (body: Schema<"PreparationInput">) =>
      call(api.PATCH("/api/v1/preparation", { body })),
  });
}

/** Replace both cached answers, including a read started before the sign-in changed. */
async function refreshAi() {
  await queryClient.cancelQueries({ queryKey: programsKey });
  return queryClient.fetchQuery({
    queryKey: programsKey,
    staleTime: 0,
    queryFn: ({ signal }) => readAi(true, signal),
  });
}

/** Whether a press was refused because the harness has no yes for who is signed in. */
export const asksForHarness = (error: unknown) =>
  error instanceof ApiError &&
  ["permission", "account_changed"].includes(error.code ?? "");

/** A refused sign-in may still be in the service's memory for half a minute, a yes in this page's. */
export function afterRefusal(code?: string | null) {
  if (code === "account_changed" || code === "permission")
    return refreshAi().catch(() => undefined);
}

/** Look again now. With `resume`, waiting job checks look at the sign-in too. */
export function useCheckAi() {
  return useApiMutation({
    touches: ["matching", "profiles"],
    mutationFn: async (resume: boolean) => {
      const programs = await refreshAi();
      if (resume) await call(api.POST("/api/v1/matching/retry"));
      return programs;
    },
  });
}

/** Wait for a pause in typing before rebuilding a disclosure preview. */
export function usePreviewText<T extends string | null>(value: T) {
  const [text, setText] = useState(value);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => setText(value), 250);
    return () => clearTimeout(timer);
  }, [text, value]);
  return text;
}
