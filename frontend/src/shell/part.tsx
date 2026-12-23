import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { loaded } from "./Broken";

/**
 * A page or a part of one whose code loads when it is first drawn, or before
 * that with `load`. Until then `waiting` is in its place. With `lazy` React
 * keeps that there for up to 300 ms, however soon the code comes.
 */
export function part<Props extends object = object>(
  read: () => Promise<{ default: ComponentType<Props> }>,
  waiting: ReactNode,
) {
  let Part: ComponentType<Props> | undefined;
  /** Load the code: drawn after that, the part is there at once. */
  const load = async () => {
    Part = (await read()).default;
  };
  function Later(props: Props) {
    const [Here, setHere] = useState(() => Part);
    useEffect(() => {
      if (!Here)
        loaded(load).then(
          () => setHere(() => Part),
          (error) =>
            // Thrown while drawing, it reaches the Boundary of the page.
            setHere(() => {
              throw error;
            }),
        );
    }, [Here]);
    return Here ? <Here {...props} /> : waiting;
  }
  return Object.assign(Later, { load });
}
