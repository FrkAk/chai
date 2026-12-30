import { PROGRAMS, type Provider } from "./programNames";

/** The page of a program that says how to install it. */
export function Get({ id }: { id: Provider }) {
  return (
    <a
      className="ch-link"
      href={PROGRAMS[id].install}
      target="_blank"
      rel="noreferrer"
    >
      Get {PROGRAMS[id].name}
    </a>
  );
}
