import { NotDone } from "../../ui/Trouble";
import { refusal } from "./words";

/** Why something about an application was not done, or that nobody knows. */
export const Refused = ({ error, what }: { error: unknown; what: string }) => (
  <NotDone
    error={error}
    what={what}
    unsure="It may have happened anyway. Look before you try again."
  >
    {refusal(error)}
  </NotDone>
);
