import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { isModKey, isTyping } from "./keys";
import { CloseButton, TextButton } from "./Button";

/** How long a slip stays when nobody points at it or works in it. */
const SLIP_MS = 6000;

export interface SlipAction {
  label: string;
  run: () => void;
  /** Undo: Ctrl+Z or ⌘Z does it too while the slip is there. */
  undo?: boolean;
}
export interface SlipWords {
  /** What happened, with the name in bold: Put aside <strong>…</strong>. */
  text: ReactNode;
  actions?: SlipAction[];
  /**
   * A control of its own among the actions, such as one line to type in. The
   * focus goes to `data-focus`, if it has one.
   */
  children?: ReactNode;
  /**
   * It did not work, or it is not over: it stays until something is done about
   * it or another one comes. Escape puts one that did not work away, and
   * every slip that has the focus.
   */
  stays?: "refused" | "working";
  /** After the person closed it: say what became of the words typed in it. */
  onClose?: () => void;
}

/** The slip itself: what happened, and what can be done about it. */
export function Slip({
  text,
  actions = [],
  children,
  onDone,
  onClose = onDone,
}: SlipWords & { onDone?: () => void }) {
  return (
    <>
      <span>{text}</span>
      {(actions.length > 0 || children) && (
        <div className="acts">
          {actions.map((action) => (
            <TextButton
              key={action.label}
              aria-keyshortcuts={action.undo ? "Control+Z Meta+Z" : undefined}
              onClick={() => {
                onDone?.();
                action.run();
              }}
            >
              {action.label}
            </TextButton>
          ))}
          {children}
        </div>
      )}
      {onClose && <CloseButton onClick={onClose} />}
    </>
  );
}

const Say = createContext<{
  say: (words: SlipWords) => void;
  take: () => void;
} | null>(null);

/** `say` shows a slip in place of the one that is there; `take` removes it. */
export function useSlip() {
  const slip = useContext(Say);
  if (!slip) throw Error("useSlip needs a Slips around it.");
  return slip;
}

/** The slip on the screen, above everything else, also above a sheet. */
function Shown({ words, onDone }: { words: SlipWords; onDone: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const before = useRef<HTMLElement>(null);
  const [held, setHeld] = useState(false);
  useLayoutEffect(() => {
    const slip = box.current!;
    slip.showPopover();
    slip.querySelector<HTMLElement>("[data-focus]")?.focus();
    // Who worked in it goes on where they were.
    return () => {
      if (slip.contains(document.activeElement))
        before.current?.focus({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    // Words that are typed in it hold it, too.
    if (held || words.stays || box.current!.querySelector("input")?.value)
      return;
    const timer = setTimeout(onDone, SLIP_MS);
    return () => clearTimeout(timer);
  }, [held, words, onDone]);
  function close() {
    onDone();
    words.onClose?.();
  }
  return (
    <div
      ref={box}
      className="ch-slip at"
      popover="manual"
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={(event) =>
        setHeld(event.currentTarget.contains(document.activeElement))
      }
      onFocus={({ relatedTarget }) => {
        setHeld(true);
        if (!box.current!.contains(relatedTarget))
          before.current = relatedTarget as HTMLElement | null;
      }}
      onBlur={(event) =>
        setHeld(event.currentTarget.contains(event.relatedTarget))
      }
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        // The page would clear or leave something, too.
        event.stopPropagation();
        close();
      }}
    >
      <Slip {...words} onDone={onDone} onClose={close} />
    </div>
  );
}

/**
 * At most one slip at a time, at the foot of the window. It goes after six
 * seconds, unless it `stays`; pointing at it or working in it holds it.
 */
export function Slips({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<{ key: number; words: SlipWords } | null>(
    null,
  );
  const count = useRef(0);
  const say = useCallback((words: SlipWords) => {
    count.current += 1;
    setShown({ key: count.current, words });
  }, []);
  const take = useCallback(() => setShown(null), []);

  useEffect(() => {
    if (!shown) return;
    const { actions, stays } = shown.words;
    const undo = actions?.find((action) => action.undo);
    /** Take back what the slip tells about, or put away one that stays. */
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && stays === "refused") {
        // Escape belongs to an open sheet first.
        if (!document.querySelector("dialog[open]")) take();
      } else if (
        undo &&
        event.key.toLowerCase() === "z" &&
        !event.shiftKey &&
        isModKey(event) &&
        !isTyping(event.target)
      ) {
        event.preventDefault();
        take();
        undo.run();
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [shown, take]);

  const value = useMemo(() => ({ say, take }), [say, take]);
  const refused = shown?.words.stays === "refused";
  const slip = shown && (
    <Shown key={shown.key} words={shown.words} onDone={take} />
  );
  return (
    <Say value={value}>
      {children}
      {/* Both stay in the page: a new region is not read aloud. */}
      <div role="status" data-slip-region>
        {!refused && slip}
      </div>
      <div role="alert" data-slip-region>
        {refused && slip}
      </div>
    </Say>
  );
}
