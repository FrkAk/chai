import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { useSlip } from "../../ui/Slip";
import { downloadFile, type StoredFile } from "./papers";

/** Save a file on this computer. */
export function Download({
  file,
  of,
  link,
}: {
  file: StoredFile;
  /** What it is, for a screen reader: "the CV". */
  of: string;
  link?: boolean;
}) {
  const [saving, setSaving] = useState(false);
  const { say } = useSlip();
  /** Fetch and save it, or say that it did not work. */
  async function get() {
    setSaving(true);
    try {
      await downloadFile(file);
    } catch {
      say({
        text: `${file.name} could not be saved. It is still in chai. Try again.`,
        stays: "refused",
      });
    } finally {
      setSaving(false);
    }
  }
  const Press = link ? TextButton : Button;
  return (
    <Press busy={saving && "Saving"} onClick={() => void get()}>
      Download<span className="unseen"> {of}</span>
    </Press>
  );
}
