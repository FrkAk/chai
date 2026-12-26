import type { ReactNode } from "react";
import { Asking, useTyped } from "../applications/Asking";

/**
 * A sheet that the person writes in. What is typed stays a draft in this
 * browser until it is kept or thrown away. When the stored words changed
 * meanwhile, the person sees both and chooses.
 */
export function Typing<Stored>({
  title,
  what,
  draftKey,
  start,
  refuses,
  read,
  write,
  onOpen,
  onClose,
  children,
}: {
  title: string;
  /** What two windows changed: "This note". */
  what: string;
  draftKey: string;
  /** The stored words, as the page knew them when this opened. */
  start: string;
  /** Whether these words cannot be kept. */
  refuses?: (words: string) => boolean;
  /** The words as they are stored now, and what they are stored in. */
  read: () => Promise<{ words: string; stored: Stored }>;
  /** Keep the words in what was read. */
  write: (words: string, stored: Stored) => Promise<unknown>;
  /** Open it again, with its draft. */
  onOpen: () => void;
  onClose: () => void;
  children: (words: string, type: (words: string) => void) => ReactNode;
}) {
  const { typed, set, keep, ...typing } = useTyped(
    draftKey,
    { words: start },
    onOpen,
    { words: [what, (words) => words] },
  );
  return (
    <Asking
      title={title}
      action="Keep it"
      disabled={refuses?.(typed.words)}
      typed={typing}
      onSubmit={() =>
        keep(
          async () => {
            const { words, stored } = await read();
            return { there: { words }, stored };
          },
          ({ words }, stored) => write(words.trim(), stored),
        )
      }
      onClose={onClose}
    >
      {children(typed.words, (words) => set({ words }))}
    </Asking>
  );
}
