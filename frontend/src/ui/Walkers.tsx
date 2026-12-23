import { useId, useRef, type CSSProperties } from "react";
import { person } from "./art";
import { TextButton } from "./Button";
import { cx } from "./cx";
import { useChoice, useStreetLight, WALKERS, type Walker } from "./look";

/** What sets each one apart, for a person who does not see them. */
const CLOTHES: Record<Walker, string> = {
  bob: "Grey hair to the chin, purple jacket and skirt, red scarf",
  short: "Short black hair, light brown suit, red tie",
  tail: "Black ponytail, dark blue jacket and skirt, red scarf",
  beard: "Brown hair and beard, blue-green suit, red scarf",
  long: "Long black hair, green dress, red scarf",
  bald: "No hair, dark grey suit, red tie",
  wrapped: "Red head scarf, sand-colored suit",
  fringe: "Black hair with a fringe, light grey suit, red tie",
  round: "Round black hair, grey suit, red scarf",
  parted: "Short red hair, blue suit, red tie",
};

/**
 * Ten figures in the snow; the chosen one stands in a lit door, as at the
 * building of a job that was taken. Without a choice the one with the red hat
 * walks the street.
 */
export function Walkers() {
  const [who, setWho] = useChoice("you");
  const light = useStreetLight();
  const name = useId();
  const all = useRef<HTMLDivElement>(null);
  return (
    <div className="stack">
      <div
        ref={all}
        className={cx("ch-walkers", light)}
        role="radiogroup"
        aria-label="Who walks your street?"
      >
        {WALKERS.map((one, at) => (
          <label key={one} style={{ "--at": at } as CSSProperties}>
            <input
              type="radio"
              name={name}
              aria-label={CLOTHES[one]}
              checked={who === one}
              onChange={() => setWho(one)}
            />
            <img src={person(one, light)} alt="" />
          </label>
        ))}
      </div>
      {who && (
        <div>
          <TextButton
            onClick={() => {
              setWho("");
              // The button goes, and the focus would go with it.
              all.current!.querySelector("input")!.focus();
            }}
          >
            Back to the red hat
          </TextButton>
        </div>
      )}
    </div>
  );
}
