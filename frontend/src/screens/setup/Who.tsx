import { href, navigate } from "../../shell/router";
import { Button } from "../../ui/Button";
import { Walkers } from "../../ui/Walkers";

/** The last question about the person. The answer stays in this browser. */
export default function Who({ withCv }: { withCv: boolean }) {
  const last = withCv ? 4 : 5;
  return (
    <>
      <p>
        This is you. On your street you walk to the job you look at, and you
        stand at the door of the job you take.
      </p>
      <Walkers />
      <p className="ch-soft">
        Question {last} of {last}. Choose nobody and the one with the red hat
        walks there. It stays in this browser, and no AI sees it. You can change
        it in Settings.
      </p>
      <div className="foot">
        <Button
          onClick={() =>
            navigate(
              href(
                "setup",
                {},
                { step: "about", ask: withCv ? "place" : "languages" },
              ),
            )
          }
        >
          Back
        </Button>
        <Button
          main
          onClick={() => navigate(href("setup", {}, { step: "jobs" }))}
        >
          Go on
        </Button>
      </div>
    </>
  );
}
