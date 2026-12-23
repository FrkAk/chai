import { Button } from "./Button";

/** Something else was typed before, and corrected: which of the two goes on. */
export function Anew({
  was,
  back,
  onBack,
  anew,
  onAnew,
}: {
  /** What was corrected, in a sentence. */
  was: string;
  back: string;
  onBack: () => void;
  anew: string;
  onAnew: () => void;
}) {
  return (
    <div className="ch-trouble stack s" role="alert">
      <p>
        <strong>{was}</strong> If you begin anew, they are lost.
      </p>
      <div className="ch-acts">
        <Button onClick={onBack}>{back}</Button>
        <Button onClick={onAnew}>{anew}</Button>
      </div>
    </div>
  );
}
