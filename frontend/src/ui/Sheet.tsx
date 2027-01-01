import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";
import { thisComputer } from "./computer";
import { cx } from "./cx";

/** A sheet of paper: its name in the bar, at most one control beside it. */
export function Sheet({
  title,
  end,
  className,
  stays,
  children,
}: {
  title: ReactNode;
  /** Beside the name: one text button, or a few plain words. */
  end?: ReactNode;
  className?: string;
  /** In sight beside what is longer. It scrolls by itself, also with the keys. */
  stays?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  const box = useRef<HTMLElement>(null);
  const [scrolls, setScrolls] = useState(false);
  // Only a sheet with more in it than it shows is a stop of the Tab key.
  useEffect(() => {
    if (!stays) return;
    const seen = new ResizeObserver(([{ target }]) =>
      setScrolls(target.scrollHeight > target.clientHeight),
    );
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, [stays]);
  return (
    <section
      ref={box}
      className={cx("ch-sheet", stays && "stays", className)}
      aria-labelledby={id}
      tabIndex={scrolls ? 0 : undefined}
    >
      <div className="bar">
        <strong id={id}>{title}</strong>
        <span>{end}</span>
      </div>
      <div className="in">{children}</div>
    </section>
  );
}

/** What goes and what stays, side by side: before deleting and before sending. */
export function GoesAndStays({
  to,
  goes,
  goesRef,
  stays,
}: {
  /** Who gets it, when something is sent and not deleted. */
  to?: string;
  goes: ReactNode[];
  goesRef?: Ref<HTMLUListElement>;
  stays: ReactNode[];
}) {
  /** One side with its list. */
  const side = (
    name: string,
    title: string,
    items: ReactNode[],
    ref?: Ref<HTMLUListElement>,
  ) => (
    <div className={to && name}>
      <strong>{title}</strong>
      <ul
        ref={ref}
        aria-label={ref ? title : undefined}
        tabIndex={ref ? -1 : undefined}
      >
        {items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    </div>
  );
  return (
    <div className="ch-two">
      {side("ch-goes", to ? `Goes to ${to}` : "Goes", goes, goesRef)}
      {side("ch-stay", to ? `Stays on ${thisComputer()}` : "Stays", stays)}
    </div>
  );
}
