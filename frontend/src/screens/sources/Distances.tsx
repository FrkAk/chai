import type { Schema } from "../../api/client";
import { TextButton } from "../../ui/Button";
import { plural } from "../../ui/format";
import { cityDraft, type CityDraft } from "./city";
import { CityPicker } from "./CityPicker";
import { MOST_PLACES } from "./form";

/** One or more cities. Clearing the last one keeps all places. */
export function Distances({
  cities,
  onChange,
}: {
  cities: CityDraft[];
  onChange: (cities: CityDraft[]) => void;
}) {
  return (
    <div className="stack s">
      {cities.map((city, index) => (
        <CityPicker
          key={index}
          value={city}
          submitted={!!city.picked}
          unknown="Try another spelling or clear this city."
          onChange={(next) => {
            const changed = [...cities];
            changed[index] = next;
            if (cities.length > 1 && !next.text && city.picked)
              changed.splice(index, 1);
            onChange(changed);
          }}
        />
      ))}
      {cities.every((city) => city.picked) && cities.length < MOST_PLACES && (
        <div>
          <TextButton onClick={() => onChange([...cities, cityDraft()])}>
            Add another city
          </TextButton>
        </div>
      )}
      {!cities.some((city) => city.text) && (
        <p>Leave the city empty to keep every place.</p>
      )}
    </div>
  );
}

type Match = Schema<"PlaceMatch">;

/** Show the employer's own wording for each ad, even when two ads have the same title. */
function Jobs({ jobs }: { jobs: Match[] }) {
  return (
    <div role="list" className="ch-rows">
      {jobs.map((job, index) => (
        <div key={index} role="listitem">
          <strong>{job.title || "No title"}</strong>
          <br />
          {job.location || "No place given"}
        </div>
      ))}
    </div>
  );
}

/** Only an ad that would otherwise have stayed is a loss. */
export function Matches({
  jobs,
  cities,
  part,
}: {
  jobs: Match[];
  cities: CityDraft[];
  part?: string;
}) {
  const lost = jobs.filter((job) => job.lost);
  const away = jobs.filter((job) => job.match === "away" && !job.lost);
  const unclear = jobs.filter((job) => job.match === "unclear");
  const near = jobs.filter((job) => job.match === "near");
  const chosen = cities.filter((city) => city.picked);
  return (
    <>
      {part && <p>Chai counted only {part}.</p>}
      {!!lost.length && (
        <div className="stack s">
          <strong>{plural(lost.length, "job")} would no longer match</strong>
          <Jobs jobs={lost} />
        </div>
      )}
      {!!away.length && (
        <details>
          <summary className="ch-link">
            {plural(away.length, "job")} {away.length === 1 ? "is" : "are"}{" "}
            farther away
          </summary>
          <Jobs jobs={away} />
        </details>
      )}
      {!!unclear.length && (
        <details>
          <summary className="ch-link">
            {plural(unclear.length, "job")} with unclear places
          </summary>
          <p>Chai keeps these jobs too.</p>
          <Jobs jobs={unclear} />
        </details>
      )}
      {!!near.length && (
        <>
          <strong>
            {chosen.length === 1
              ? "Within " + chosen[0].km + " km"
              : "Within your distances"}
          </strong>
          <Jobs jobs={near} />
        </>
      )}
    </>
  );
}
