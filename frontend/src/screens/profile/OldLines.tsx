import type { Highlight } from "./data";

export const NO_CV_LINE = "No matching line in your old CV.";

/** The numbered lines the owner can compare with a proposed or saved fact. */
export function OldLines({
  source,
  titled = true,
}: {
  source: Highlight["cv_source"];
  titled?: boolean;
}) {
  if (!source) return null;
  const lines = Object.entries(source);
  return (
    <span className="cv-old any ch-soft">
      {lines.length
        ? (titled ? "In your old CV\n" : "") +
          lines.map(([n, line]) => n + ". " + line).join("\n")
        : NO_CV_LINE}
    </span>
  );
}
