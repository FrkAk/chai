import { useContext, useLayoutEffect, useState, type Ref } from "react";
import { queryClient } from "../../query/query";
import { Button, TextButton } from "../../ui/Button";
import { keyOf } from "../../ui/drafts";
import { Check, Field, Input } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { useTyped, useWaysOut } from "../applications/Asking";
import { Moved, type Application } from "../applications/data";
import { NOTHING, draftOf } from "./AskedFor";
import type { Requirement } from "./data";

/** The form of one more requirement. What is typed stays a draft. */
export default function OneMore({
  app,
  ref,
  onKeep,
  onOpen,
  onClose,
}: {
  app: Application;
  ref: Ref<HTMLFormElement>;
  /** Keep it; the answer tells whether that worked. */
  onKeep: (added: Requirement) => Promise<boolean>;
  onOpen: () => void;
  onClose: () => void;
}) {
  const { typed, set, ...typing } = useTyped(draftOf(app), NOTHING, onOpen);
  const { leave, cancel, noRoom } = useWaysOut(typing, onClose);
  const [save, setSave] = useState<"editing" | "saving" | number>("editing");
  const busy = save !== "editing";
  // Closing before the first requirement is drawn removes the heading that
  // takes focus. Wait only for the version already read, even if a refresh failed.
  useLayoutEffect(() => {
    if (typeof save === "number" && app.version >= save) onClose();
  }, [save, app.version, onClose]);
  const moved = useContext(Moved);
  const text = typed.text.trim();
  return (
    <form
      ref={ref}
      className="stack desk-one-more"
      onKeyDown={(event) => event.key === "Escape" && !busy && leave()}
      onSubmit={(event) => {
        event.preventDefault();
        if (!text || busy) return;
        setSave("saving");
        void onKeep({
          // Its id stays with the draft: sent twice it is still one.
          id: keyOf(draftOf(app)),
          text,
          blocking: typed.blocking,
          kind: "other",
          note: "",
          resolved: false,
        }).then((kept) => {
          if (!kept) return setSave("editing");
          typing.forget();
          const latest = queryClient.getQueryData<Application>([
            "applications",
            "one",
            app.id,
          ]);
          setSave(latest?.version ?? app.version);
        });
      }}
    >
      <Fields busy={busy}>
        <Field label="What else do they ask for?">
          <Input
            autoFocus
            value={typed.text}
            maxLength={2000}
            onChange={(event) => set({ text: event.target.value })}
          />
        </Field>
        <Check
          checked={typed.blocking}
          onChange={(event) => set({ blocking: event.target.checked })}
        >
          It must be done before sending
        </Check>
      </Fields>
      {moved && !busy && <p role="status">{moved}</p>}
      {noRoom}
      <div className="ch-acts">
        <Button type="submit" busy={busy && "Saving"} disabled={!text}>
          Add it
        </Button>
        <TextButton disabled={busy} onClick={cancel}>
          Cancel
        </TextButton>
      </div>
    </form>
  );
}
