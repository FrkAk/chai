import { Button } from "./Button";
import { AT_COMPUTER } from "./computer";
import { Over } from "./Over";

/** On a device, in place of a sheet that would ask a harness. */
export function AtComputer({
  title,
  onClose,
}: {
  title: string;
  onClose: () => void;
}) {
  return (
    <Over title={title} size="slim" onClose={onClose}>
      <p>{AT_COMPUTER}</p>
      <div className="foot">
        <Button onClick={onClose}>Close</Button>
      </div>
    </Over>
  );
}
