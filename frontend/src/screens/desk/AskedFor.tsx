// What an employer asks for beside the papers: requirements, and the
// questions of their form.
import { useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { focusPage, onceGone } from "../../shell/Main";
import { TextButton } from "../../ui/Button";
import { differing, forgetKey, readDraft } from "../../ui/drafts";
import { Check } from "../../ui/Field";
import type { Application } from "../applications/data";
import { Refused } from "../applications/Refused";
import { Answers } from "./Answers";
import { useChange, type Requirement } from "./data";
import { sheet } from "./sheets";

const OneMore = sheet("Add a requirement", () => import("./OneMore"));

/** Where the draft of one more requirement is kept, and an empty one. */
export const draftOf = (app: Application) => `requirement-${app.id}`;
export const NOTHING = { text: "", blocking: false };

/** Said when one that is there already is left alone. */
const leftAlone = (message: string) => new ApiError({ message }, 409);

/** Whether one more is being typed. One that was begun before is gone on with. */
export const useAsking = (app: Application) =>
  useState(() => !!readDraft(draftOf(app), { was: NOTHING, typed: NOTHING }));

/**
 * What they ask for: tick it, take it out, add one. A desk shows it once there
 * is something in it or one is being typed: an empty list would look like work.
 */
export function Requirements({
  app,
  adding,
  onAdding,
}: {
  app: Application;
  /** One more is being typed. */
  adding: boolean;
  onAdding: (adding: boolean) => void;
}) {
  const [error, setError] = useState<unknown>(null);
  const { sendAll, put, told, busy } = useChange(app);
  const items = app.requirements;
  const head = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFormElement>(null);
  /** Do it, or say why not. */
  async function tried<T>(write: Promise<T>) {
    setError(null);
    try {
      return await write;
    } catch (refused) {
      setError(refused);
      return null;
    }
  }
  /** Add one, once: after an answer that was lost it is there already. */
  async function add(added: Requirement) {
    const { text, blocking } = await put(added);
    if (text !== added.text || blocking !== added.blocking) {
      forgetKey(draftOf(app));
      throw leftAlone(
        "What you sent before is in the list already. Add this one again if you want it too.",
      );
    }
    return true;
  }
  /** Continue at the list, or the page when the last requirement is gone. */
  function focusList() {
    if (head.current) head.current.focus();
    else focusPage();
  }
  /** Take one out. Undo puts it back in its place, whatever came since. */
  async function takeOut(item: Requirement) {
    const place = items.indexOf(item);
    const changed = await tried(
      sendAll(items.filter((other) => other !== item)),
    );
    if (!changed) return;
    focusList();
    told(
      <>
        Took out <strong>{item.text}</strong>.
      </>,
      changed,
      async () => {
        if (differing(item, await put(item, { place })).length)
          throw leftAlone(
            "This is in the list again, but not as it was. Chai left it as it is.",
          );
      },
    );
  }
  return (
    <section className="stack s" aria-label="What they ask for">
      <h2 ref={head} tabIndex={-1} className="ch-sign">
        What they ask for
      </h2>
      {items.length > 0 && (
        <ul className="desk-asked">
          {items.map((item) => (
            <li key={item.id} className="ch-row">
              <div className="grow">
                <Check
                  checked={item.resolved}
                  disabled={busy}
                  onChange={(event) =>
                    void tried(
                      sendAll(
                        items.map((other) =>
                          other.id === item.id
                            ? { ...other, resolved: event.target.checked }
                            : other,
                        ),
                      ),
                    )
                  }
                >
                  <strong>{item.text}</strong>{" "}
                  {[
                    item.blocking &&
                      !item.resolved &&
                      "Must be done before sending",
                    item.note,
                  ]
                    .filter(Boolean)
                    .join(". ")}
                </Check>
              </div>
              <TextButton
                aria-label={`Take out: ${item.text}`}
                disabled={busy}
                onClick={() => void takeOut(item)}
              >
                Take out
              </TextButton>
            </li>
          ))}
        </ul>
      )}
      {!!error && <Refused error={error} what="Not kept." />}
      {adding ? (
        <OneMore
          ref={form}
          app={app}
          onKeep={async (added) => !!(await tried(add(added)))}
          onOpen={() => onAdding(true)}
          onClose={() => {
            onceGone(form.current, focusList);
            onAdding(false);
          }}
        />
      ) : (
        <TextButton onClick={() => onAdding(true)}>
          Add a requirement
        </TextButton>
      )}
    </section>
  );
}

/** Questions can be added until the application is sent. */
export function Questions({ app }: { app: Application }) {
  return (
    <section aria-label="Questions on their form">
      <h2 className="ch-sign">Questions on their form</h2>
      <Answers app={app} />
    </section>
  );
}
