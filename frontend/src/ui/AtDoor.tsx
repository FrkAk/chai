import { person, type Building, type Light } from "./art";
import { cx } from "./cx";
import { useChoice } from "./look";

/**
 * Who took the job, at the door of its building. The picture of the building
 * has the figure with the red hat there; another one stands before it.
 */
export function AtDoor({ of, light }: { of: Building; light: Light }) {
  const [who] = useChoice("you");
  return (
    who && <img className={cx("at-door", of)} src={person(who, light)} alt="" />
  );
}
