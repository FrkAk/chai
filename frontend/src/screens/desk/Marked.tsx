import { useState } from "react";
import type { Schema } from "../../api/client";
import { Button } from "../../ui/Button";
import { Over } from "../../ui/Over";
import { CopyButton } from "../../ui/Paper";
import { MarkedText, Warnings, type Check } from "./MarkedText";

/** Remind the person what to check, without adding the warning to the form text. */
export function CopyAnswer({
  text,
  draft,
  label,
}: {
  text: string;
  draft: Check;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const title = (
    <>Copy{label && <span className="unseen"> the answer to {label}</span>}</>
  );
  if (!draft.marks?.length && draft.looked !== false)
    return <CopyButton text={text}>{title}</CopyButton>;
  return (
    <>
      <Button onClick={() => setOpen(true)}>{title}</Button>
      {open && (
        <Over title="Check before copying" onClose={() => setOpen(false)}>
          <Warnings {...draft} />
          <div className="foot">
            <CopyButton text={text}>Copy anyway</CopyButton>
          </div>
        </Over>
      )}
    </>
  );
}

/** Kept answers carry the same warnings even after the talk is gone. */
export default function Marked(props: {
  text: string;
  draft: Schema<"KeptDraft">;
  label: string;
  checking?: boolean;
}) {
  return (
    <div className="stack s">
      <MarkedText {...props} />
      <div className="ch-acts">
        {props.checking ? (
          <span>Being checked</span>
        ) : (
          <CopyAnswer {...props} />
        )}
      </div>
    </div>
  );
}
