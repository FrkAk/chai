// Asking the person's own AI for names of their work, and adding the searches
// they chose. A proposal adds nothing: that is the person's press.
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { writeSection } from "../../query/preferences";
import { aiAsked } from "../../query/shell";
import { sending, type Row } from "./names";
import { TOUCHES } from "./queries";

/** A program that was just stopped needs a moment to end. */
const ENDING_MS = 5000;
const AGAIN_MS = 500;

/** Everything that would be sent, before the person allows it. */
export function usePreview() {
  return useQuery({
    queryKey: ["sources", "proposal-preview"],
    // What is allowed must be what is shown: never an older one.
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/sources/proposal/preview", { signal })),
  });
}

/** Allow the text once, and start. */
export function useAsk() {
  return useApiMutation({
    // A refusal can mean that another model was chosen: that is read again too.
    touches: ["sources", "preparation"],
    networkMode: "always",
    onSuccess: aiAsked,
    mutationFn: async (body: Schema<"SearchProposalStart">) => {
      const until = Date.now() + ENDING_MS;
      for (;;)
        try {
          return await call(api.POST("/api/v1/sources/proposal", { body }));
        } catch (error) {
          const ending = error instanceof ApiError && error.code === "busy";
          if (!ending || Date.now() > until) throw error;
          await new Promise((done) => setTimeout(done, AGAIN_MS));
        }
    },
  });
}

/** Stop the run, or forget its searches once the person decided. */
export function useEnd(how: "stop" | "close") {
  return useApiMutation({
    touches: ["sources"],
    networkMode: "always",
    mutationFn: (proposal_id: string) =>
      call(
        api.POST(`/api/v1/sources/proposal/${how}`, { body: { proposal_id } }),
      ),
  });
}

/**
 * Put the titles into What I look for, then add the rows at `taken` one after
 * another, each with its own answer. Without the titles nothing is added. The
 * proposal is over once all is added, which is what it answers.
 */
export function useAddRows(proposal?: string) {
  return useApiMutation({
    touches: [...TOUCHES, "preferences", "jobs"],
    networkMode: "always",
    mutationFn: async ({
      looking,
      rows,
      sites,
      taken,
      onRows,
      onAdded,
    }: {
      /** What I look for with the titles, if they go there. */
      looking?: Schema<"PreferencesUpdate">;
      rows: Row[];
      sites: string[];
      taken: number[];
      /** The rows, after each step. */
      onRows: (rows: Row[]) => void;
      /** All of them are added; it runs also when the page was left. */
      onAdded: () => void;
    }) => {
      if (looking) await writeSection("looking_for", looking);
      let now = rows;
      const set = (at: number, row: Row) => {
        now = now.map((one, index) => (index === at ? row : one));
        onRows(now);
      };
      for (const at of taken) {
        const { row, item } = sending(now[at], sites);
        set(at, row);
        try {
          const { items } = await call(
            api.POST("/api/v1/sources/batch", { body: { items: [item] } }),
          );
          const [{ ok, error }] = items;
          set(at, {
            ...row,
            added: ok,
            wrong: ok ? "" : String(error?.message ?? ""),
          });
        } catch (error) {
          const answered = error instanceof ApiError;
          set(at, {
            ...row,
            wrong: answered
              ? error.fields[0] || error.message
              : "Chai did not answer. Add it again: nothing is added twice.",
          });
          if (!answered) break;
        }
      }
      if (!taken.every((at) => now[at].added)) return false;
      onAdded();
      if (proposal)
        await call(
          api.POST("/api/v1/sources/proposal/close", {
            body: { proposal_id: proposal },
          }),
        ).catch(() => {
          // The searches are added. The page then says that chai has them.
        });
      return true;
    },
  });
}
