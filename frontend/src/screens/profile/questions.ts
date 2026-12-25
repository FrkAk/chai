// chai's questions about Profile and the answers to them.
import { useQuery } from "@tanstack/react-query";
import { ApiError, api, call, type Schema } from "../../api/client";

export type Question = Schema<"CareerQuestion">;
export type Answer = Schema<"HighlightAnswer">;

/** The questions of one sitting. Every change of Profile reads them again. */
export function useQuestions() {
  return useQuery({
    queryKey: ["career", "questions"],
    queryFn: async ({ signal }) => {
      const context = await call(
        api.GET("/api/v1/workspace/context", {
          params: { query: { include: ["questions"] } },
          signal,
        }),
      );
      return context.questions ?? [];
    },
  });
}

/** Keep an answer. chai refuses it when what the person read has changed. */
export async function sendAnswer(answer: Answer, text?: string) {
  const { items } = await call(
    api.POST("/api/v1/career/highlights/batch", {
      body: { items: [{ answer, text }] },
    }),
  );
  const { ok, error } = items[0];
  if (!ok)
    throw new ApiError(error ?? {}, (error as { status: number }).status);
}
