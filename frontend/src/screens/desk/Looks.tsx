import { useState } from "react";
import type { Schema } from "../../api/client";
import { Button, TextButton } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { capital } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Trouble } from "../../ui/Trouble";

type Look = Schema<"Look">;

/** Bring a refusal into view once, without pulling the person away from another choice. */
const showError = (node: HTMLElement | null) =>
  node?.scrollIntoView({ block: "center" });

interface Choice {
  chosen: Look;
  disabled: boolean;
  choose: (look: Look) => void;
}

/** Keep the same order and selection marks on the thumbnails and the large example. */
function LookButtons({
  chosen,
  disabled,
  choose,
  large,
  current,
}: Choice & { large?: boolean; current?: Look }) {
  return (
    <div className={large ? "ch-acts" : "desk-looks"}>
      {(
        ["classic", "modern", "executive", "leadership", "compact"] as const
      ).map((name) => (
        <Button
          key={name}
          main={chosen === name}
          aria-pressed={chosen === name}
          data-focus={large && chosen === name ? "" : undefined}
          disabled={disabled}
          onClick={() => choose(name)}
        >
          {!large && <img src={`/assets/cv-${name}.webp`} alt="" />}
          {capital(name)}
          {current === name && " (current)"}
        </Button>
      ))}
    </div>
  );
}

/** Choose whether the portrait prints on the CV. */
export function PhotoChoice({
  photo,
  disabled,
  choose,
}: {
  photo: boolean;
  disabled: boolean;
  choose: (include: boolean) => void;
}) {
  return (
    <div className="ch-acts">
      {[false, true].map((include) => (
        <Button
          key={String(include)}
          main={photo === include}
          aria-pressed={photo === include}
          disabled={disabled}
          onClick={() => choose(include)}
        >
          {include ? "With photo" : "Without photo"}
        </Button>
      ))}
    </div>
  );
}

/** Trying looks on the example leaves the order alone until the person chooses one. */
export function Looks({ photo, ...choice }: Choice & { photo: boolean }) {
  const [open, show] = useState(false);
  return (
    <Field group label="Look of the CV">
      <LookButtons {...choice} />
      <TextButton disabled={choice.disabled} onClick={() => show(true)}>
        See it large
      </TextButton>
      {open && (
        <LookWindow
          chosen={choice.chosen}
          photo={photo}
          onClose={() => show(false)}
          onUse={(look) => {
            choice.choose(look);
            show(false);
          }}
        />
      )}
    </Field>
  );
}

/** Preview an invented CV before ordering a new one or reprinting a saved one. */
export function LookWindow({
  chosen,
  photo,
  print,
  onClose,
  onUse,
}: {
  chosen: Look;
  photo: boolean;
  print?: { hasPhoto: boolean; busy: boolean; error?: string };
  onClose: () => void;
  onUse: (look: Look, withPhoto: boolean) => void;
}) {
  const [sample, show] = useState(chosen);
  const [include, setPhoto] = useState(photo);
  const [zoom, setZoom] = useState(false);
  const busy = !!print?.busy;
  return (
    <Over
      size="wide"
      title={print ? "Change the look" : "Example CV for an invented person"}
      onClose={onClose}
    >
      {print && (
        <p>
          Try a look on this example. Chai prints the same words and keeps your
          current CV.
        </p>
      )}
      <LookButtons
        large
        chosen={sample}
        current={print && chosen}
        disabled={busy}
        choose={show}
      />
      {print?.hasPhoto && (
        <PhotoChoice photo={include} disabled={busy} choose={setPhoto} />
      )}
      <div
        className="desk-sample"
        key={sample}
        tabIndex={0}
        role="group"
        aria-label="Example CV"
      >
        <img
          src={`/assets/cv-${sample}-${include ? "photo" : "large"}.webp`}
          alt={`Deniz Kaya’s ${sample} CV ${include ? "with" : "without"} a photo`}
          style={{ width: zoom ? "auto" : "100%" }}
        />
      </div>
      {print?.error && (
        <div ref={showError}>
          <Trouble short={print.error} />
        </div>
      )}
      <div className="foot">
        <TextButton onClick={() => setZoom(!zoom)}>
          {zoom ? "Fit to width" : "Zoom in"}
        </TextButton>
        <Button
          main
          busy={busy && "Printing"}
          disabled={!!print && sample === chosen && include === photo}
          onClick={() => onUse(sample, include)}
        >
          Use this look
        </Button>
      </div>
    </Over>
  );
}
