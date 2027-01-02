// Ending a request for names of the person's work, and adding the searches they
// chose. A proposal adds nothing: that is the person's press.
import { api, ApiError, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { writeSection } from "../../query/preferences";
import { sending, type Row } from "./names";
import { TOUCHES } from "./queries";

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
