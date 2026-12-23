import { cx } from "../../ui/cx";

/** The steps of a longer way, with the ones behind and the one of now. */
export function StepBar({ steps, now }: { steps: string[]; now: number }) {
  return (
    <ol className="ch-steps" aria-label="Steps">
      {steps.map((step, index) => (
        <li
          key={step}
          className={cx(index < now && "done", index === now && "now")}
          aria-current={index === now ? "step" : undefined}
        >
          {step}
        </li>
      ))}
    </ol>
  );
}
