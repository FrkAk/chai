// What taking a stamp back sends. No React: tests/desk.test.mjs runs it directly.
import type { Application, Patch } from "../applications/data";
import { recorded } from "../applications/list.ts";
import { newest } from "../applications/words.ts";

/** What takes the stamp an application has off again, with its answer. */
export function withoutStamp(app: Application): Patch {
  if (app.stage === "applied") return { stage: "shortlisted" };
  const reply = newest(app, app.stage);
  const replies = app.replies.filter((other) => other !== reply);
  // An answer comes only to what was sent.
  const stage = recorded({ applied_at: "sent", replies });
  if (!reply) return { stage: app.stage === stage ? "applied" : stage };
  return { stage, reply: { id: reply.id, remove: true } };
}
