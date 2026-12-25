// What the list changes: one application or several, each change told in a
// slip that takes it back.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api, call, MAX_ROWS, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { isRefusal } from "../../api/refusal";
import { named, plural } from "../../ui/format";
import { useSlip, type SlipAction } from "../../ui/Slip";
import {
  patchApplication,
  readApplication,
  TOUCHES,
  type Application,
  type ApplicationRow,
} from "./data";
import { undoOf, type Patch } from "./list";
import { nameOf, refusal } from "./words";

/** A change that was made, with the one that takes it back. */
interface Done {
  app: ApplicationRow;
  version: number;
  undo: Patch;
}
/**
 * What is known about one of several: it was changed, it was refused, no
 * answer came, or it was not tried any more.
 */
type Became = Done | "refused" | "unsure" | "untried";
/** What is known after a request failed. */
const failed = (error: unknown) => (isRefusal(error) ? "refused" : "unsure");

/** How several applications ended. */
export type Close = Pick<
  Schema<"ApplicationBulk">,
  "outcome" | "closed_on" | "closing_note"
>;
/** A change, or how it follows from what is written down about an application. */
type Change = Patch | ((app: Application) => Patch);
/** What is done with several applications: close them, or change each one. */
type Together = { close: Close } | { change: Change };

/** Change one application as it is in the list, not as it became meanwhile. */
async function changeOne(app: ApplicationRow, change: Change): Promise<Done> {
  const before = await readApplication(app.id);
  const patch = typeof change === "function" ? change(before) : change;
  const after = await patchApplication(app.id, app.version, patch);
  return { app, version: after.version, undo: undoOf(before, after) };
}

/** Close as many as one request takes; each one opens again where it was. */
async function closeSome(
  apps: ApplicationRow[],
  close: Close,
): Promise<Became[]> {
  const { items } = await call(
    api.POST("/api/v1/applications/bulk", {
      body: {
        action: "close",
        ...close,
        items: apps.map(({ id, version }) => ({
          id,
          expected_version: version,
        })),
      },
    }),
  );
  return apps.map((app) => {
    const item = items.find(({ id, ok }) => ok && id === app.id);
    return item
      ? {
          app,
          version: item.result!.version as number,
          undo: { stage: app.stage as Patch["stage"] },
        }
      : "refused";
  });
}

/** Close them, one request after the other. The first that fails is the last. */
async function closeAll(apps: ApplicationRow[], close: Close) {
  const became: Became[] = [];
  while (became.length < apps.length) {
    const some = apps.slice(became.length, became.length + MAX_ROWS);
    try {
      became.push(...(await closeSome(some, close)));
    } catch (error) {
      // Nothing was changed at all: the reason says more than a count.
      if (!became.length && isRefusal(error)) throw error;
      became.push(...some.map(() => failed(error)));
      while (became.length < apps.length) became.push("untried");
    }
  }
  return became;
}

/**
 * Change applications and say so. `rows` are those on the screen: trying
 * again needs each one as it is then.
 */
export function useChanges(rows: ApplicationRow[]) {
  const { say } = useSlip();
  const now = useRef(rows);
  useLayoutEffect(() => {
    now.current = rows;
  });
  // A second press while the first one is still on its way sends nothing.
  const under = useRef(new Set<string>());
  const [busy, setBusy] = useState(false);
  const { mutateAsync } = useApiMutation({
    touches: TOUCHES,
    // A change that cannot reach chai says so instead of waiting.
    networkMode: "always",
    mutationFn: (run: () => Promise<unknown>) => run(),
  });
  /** Run a write; the lists are read again before it ends. */
  const write = <T,>(run: () => Promise<T>) => mutateAsync(run) as Promise<T>;

  /** Undo: every application as it was, and a word when one is not. */
  const undo = (done: Done[]): SlipAction => ({
    label: "Undo",
    undo: true,
    run: () =>
      void write(() =>
        Promise.all(
          done.map(({ app, version, undo }) =>
            patchApplication(app.id, version, undo).then(
              () => null,
              (error: unknown) => error,
            ),
          ),
        ),
      ).then((back) => {
        const left = done.filter((_, index) => back[index]);
        const errors = back.filter(Boolean);
        // Without an answer nobody knows. A second try is safe: it is refused
        // when the first one did reach chai.
        const lost = left.filter((_, index) => !isRefusal(errors[index]));
        if (left.length)
          say({
            text: (
              <>
                Could not take back{" "}
                <strong>{named(left.map(({ app }) => nameOf(app)))}</strong>.{" "}
                {refusal(
                  errors.find((error) => !isRefusal(error)) ?? errors[0],
                )}
              </>
            ),
            actions: lost.length ? [{ ...undo(lost), label: "Try again" }] : [],
            stays: "refused",
          });
        else
          say({
            text:
              done.length === 1 ? (
                <>
                  <strong>{nameOf(done[0].app)}</strong> is as it was.
                </>
              ) : (
                "All are as they were."
              ),
          });
      }),
  });

  /** Change one application and say `text`. It fails when it is refused. */
  async function one(app: ApplicationRow, patch: Change, text: ReactNode) {
    if (under.current.has(app.id)) return false;
    under.current.add(app.id);
    setBusy(true);
    try {
      await write(async () => {
        // Said before the list shows it: Undo always takes back the last one.
        const done = await changeOne(app, patch);
        say({ text, actions: [undo([done])] });
      });
      return true;
    } finally {
      under.current.delete(app.id);
      setBusy(false);
    }
  }

  /**
   * Do one thing with several. The slip names what it could not change, and
   * the ids of those are the answer: they stay picked.
   */
  async function several(
    apps: ApplicationRow[],
    what: Together,
    /** "Closed", "Opened again". */
    did: string,
    /** Reopen the choice on the desk before writing again. */
    decideAgain?: (rows: ApplicationRow[]) => void,
  ): Promise<string[]> {
    if (!apps.length || under.current.size) return [];
    for (const { id } of apps) under.current.add(id);
    setBusy(true);
    try {
      const all = await write(() =>
        "close" in what
          ? closeAll(apps, what.close)
          : Promise.all(
              apps.map((app) => changeOne(app, what.change).catch(failed)),
            ),
      );
      const done = all.filter((became) => typeof became === "object");
      const [refused, unsure, untried] = ["refused", "unsure", "untried"].map(
        (became) => apps.filter((_, index) => all[index] === became),
      );
      const count = (of: unknown[]) => plural(of.length, "application");
      // One without an answer may be done: it is looked at first.
      // Only priority can be tried on refreshed rows. Reopening or closing
      // them needs a new decision, even if a different row failed first.
      const priority =
        "change" in what &&
        typeof what.change !== "function" &&
        "priority" in what.change;
      const next = priority || decideAgain ? [...refused, ...untried] : untried;
      const again = {
        label: "Try again",
        run: () => {
          if (decideAgain) return decideAgain(next);
          const ids = new Set(next.map(({ id }) => id));
          void several(
            priority ? now.current.filter(({ id }) => ids.has(id)) : untried,
            what,
            did,
          );
        },
      };
      say({
        text: (
          <>
            {done.length > 0 && `${did} ${count(done)}. `}
            {refused.length > 0 && (
              <>
                <strong>{named(refused.map(nameOf))}</strong> could not be
                changed.{" "}
              </>
            )}
            {unsure.length > 0 &&
              `Chai did not answer for ${count(unsure)}, so look before you try again. `}
            {untried.length > 0 && `Not tried: ${count(untried)}.`}
          </>
        ),
        actions: [
          ...(next.length ? [again] : []),
          ...(done.length ? [undo(done)] : []),
        ],
        stays: done.length < apps.length ? "refused" : undefined,
      });
      return [...refused, ...untried, ...unsure].map(({ id }) => id);
    } catch (error) {
      say({ text: refusal(error), stays: "refused" });
      return apps.map(({ id }) => id);
    } finally {
      under.current.clear();
      setBusy(false);
    }
  }

  /** Say why something did not happen, until it is put away. */
  const refuse = (error: unknown) =>
    say({ text: refusal(error), stays: "refused" });
  return { one, several, refuse, busy };
}
