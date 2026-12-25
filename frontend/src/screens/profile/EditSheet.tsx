// The sheet around a form of Profile. Leaving it keeps a draft in this browser;
// Cancel throws the changes away, and Undo brings them back.
import { useRef, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { Button, TextButton } from "../../ui/Button";
import { keepDraft } from "../../ui/drafts";
import { plural } from "../../ui/format";
import { isModKey } from "../../ui/keys";
import { useLeaving } from "../../ui/Leaving";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import type { Forms } from "./save";
import { Both } from "../../ui/Both";
import { Failed } from "./sheets";

export function EditSheet<Draft>({
  title,
  what,
  draftKey,
  form,
  changes,
  ready = () => true,
  first,
  drop = () => () => undefined,
  onOpen,
  onClose,
  children,
}: {
  title: string;
  /** What two windows changed: "This entry". */
  what: string;
  draftKey: string;
  form:
    | Forms<Draft>
    | (Pick<Forms<Draft>, "draft" | "busy" | "reset" | "trouble"> & {
        keep: () => void;
      });
  /** How many things are changed and not kept. */
  changes: number;
  /** Whether the form can be kept; it shows itself what is still missing. */
  ready?: () => boolean;
  /** At the left of the foot: Delete this entry. */
  first?: ReactNode;
  /** Throw away what is not in the draft, such as files; gives the way back. */
  drop?: () => () => void;
  /** Open the sheet again with what is stored: its draft, or the record. */
  onOpen: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  const { say } = useSlip();
  const { draft, busy, trouble } = form;
  const main = useRef<HTMLButtonElement>(null);

  /** Keep the form, or close it when there is nothing to keep. */
  function keep() {
    if (busy || !ready()) return;
    if (changes) void form.keep();
    else close();
  }

  /** Leave the field first: a word still in it is taken only then. */
  function send() {
    flushSync(() => main.current?.focus());
    main.current?.form?.requestSubmit();
  }

  /** Leave without a draft. */
  function close() {
    form.reset();
    onClose();
  }

  /** Leave; what was typed stays a draft. */
  const { leave, noRoom } = useLeaving(
    draftKey,
    () => {
      if (!changes) return close();
      onClose();
      say({
        text: `${plural(changes, "change")} not kept yet. Your draft stays in this browser.`,
        actions: [{ label: "Go on editing", run: onOpen }],
      });
    },
    cancel,
  );

  /** Throw the changes away, with one way back. */
  function cancel() {
    if (busy) return;
    const back = drop();
    close();
    if (!changes) return;
    say({
      text: `Threw away ${plural(changes, "change")}.`,
      actions: [
        {
          label: "Undo",
          undo: true,
          run: () => {
            back();
            keepDraft(draftKey, draft);
            onOpen();
          },
        },
      ],
    });
  }

  return (
    <Over
      title={title}
      size="wide"
      onClose={() => {
        if (!busy) leave();
      }}
    >
      <form
        className="cv-form"
        aria-label={title}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          keep();
        }}
        onKeyDown={(event) => {
          if (event.key !== "Enter" || !isModKey(event.nativeEvent)) return;
          event.preventDefault();
          send();
        }}
      >
        <fieldset className="cv-form" disabled={busy}>
          {children}
        </fieldset>
        <Failed failure={trouble} />
        {noRoom}
        <div className="foot">
          {first}
          <span className="ch-acts cv-end">
            <TextButton onClick={cancel}>Cancel</TextButton>
            <Button
              ref={main}
              main
              type="submit"
              busy={busy && "Keeping it"}
              // A field that is left can move the button from under the press.
              onMouseDown={(event) => event.preventDefault()}
              onClick={(event) => {
                event.preventDefault();
                send();
              }}
            >
              Keep it
            </Button>
          </span>
        </div>
      </form>
      {"clashes" in form && form.clashes.length > 0 && (
        <Both
          clashes={form.clashes}
          what={what}
          onMine={keep}
          onTheirs={() => {
            form.reset();
            onOpen();
          }}
          onClose={form.later}
        />
      )}
    </Over>
  );
}
