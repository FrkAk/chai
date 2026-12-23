import { useState, type DragEvent } from "react";
import { cx } from "./cx";
import { refusal, type FileRule } from "./files";
import { Button } from "./Button";
import { Trouble } from "./Trouble";
import { useChooser } from "./Field";

/** The box a file is let go over, or chosen with. */
export function DropBox({
  title,
  hint,
  over,
  onChoose,
}: {
  title: string;
  hint?: string;
  over?: boolean;
  onChoose?: () => void;
}) {
  return (
    <div className={cx("ch-drop", over && "over")}>
      <strong>{over ? "Let go to add this file" : title}</strong>
      {!over && hint && <span>{hint}</span>}
      {!over && <Button onClick={onChoose}>Choose a file</Button>}
    </div>
  );
}

/** A file on its way. `share` is from 0 to 1, if it is known. */
export function Adding({ name, share }: { name: string; share?: number }) {
  return (
    <div role="status">
      <strong className="any">Adding {name}</strong>
      {share !== undefined && (
        <div className="ch-fill">
          <i style={{ width: `${share * 100}%` }} />
        </div>
      )}
    </div>
  );
}

/**
 * Add one file: let go over the box, or choose it. A wrong kind, an empty or
 * a too big file is refused here, before anything is sent.
 */
export function Drop({
  title,
  hint,
  rule,
  adding,
  refused,
  onFile,
}: {
  /** "Drop your CV here" */
  title: string;
  /** What it takes: "One PDF, up to 20 MB". */
  hint: string;
  rule: FileRule;
  /** The file on its way, in place of the box. */
  adding?: { name: string; share?: number };
  /** Why chai did not take the last file, in one sentence. */
  refused?: string;
  onFile: (file: File) => void;
}) {
  // The height of the box while a file is over it, else 0.
  const [over, setOver] = useState(0);
  const [wrong, setWrong] = useState<ReturnType<typeof refusal>>(null);

  /** Check what came and hand it on. */
  function take(files: File[]) {
    if (!files.length) return;
    const no =
      files.length > 1
        ? { what: "These are several files.", help: "Add one at a time." }
        : refusal(files[0], rule);
    setWrong(no);
    if (!no) onFile(files[0]);
  }

  const chooser = useChooser(take, { accept: rule.kinds.join() });

  /** The browser opens a file that nobody takes: always say no to that. */
  function onDrag(event: DragEvent) {
    event.preventDefault();
    setOver(event.type === "dragover" ? event.currentTarget.clientHeight : 0);
  }

  if (adding) return <Adding {...adding} />;
  return (
    <>
      <div
        // The box has less in it then: without its height the file would be
        // beside it, over it, beside it.
        style={{ minHeight: over || undefined }}
        onDragOver={onDrag}
        onDragLeave={onDrag}
        onDrop={(event) => {
          onDrag(event);
          take([...event.dataTransfer.files]);
        }}
      >
        <DropBox
          title={title}
          hint={hint}
          over={over > 0}
          onChoose={chooser.open}
        />
        {chooser.field}
      </div>
      {wrong ? (
        <Trouble short={wrong.what}>{wrong.help}</Trouble>
      ) : (
        refused && <Trouble short={refused} />
      )}
    </>
  );
}
