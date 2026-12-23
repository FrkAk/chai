import type { ReactNode } from "react";
import { film, type Light } from "./art";
import { cx } from "./cx";

/** A film of four frames in its window. Its rules are in life.css. */
export function Reel({ src, className }: { src: string; className?: string }) {
  return (
    <span className={cx("reel", className)} aria-hidden="true">
      <img src={src} alt="" />
    </span>
  );
}

/** Snow and a gull over the street. */
export function Air({ light }: { light: Light }) {
  return (
    <span className={`air ${light}`} aria-hidden="true">
      <i />
      <Reel className="gull" src={film("gull", light)} />
    </span>
  );
}

/** A long wait for the AI: the spoon goes round, the words say how long. */
export function Brew({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="brew" role="status">
      <Reel src={film("stir", "day")} />
      <div>
        <div className="ch-lead">{title}</div>
        <p>{children}</p>
      </div>
    </div>
  );
}
