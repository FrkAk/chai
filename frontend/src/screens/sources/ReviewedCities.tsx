import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { Over } from "../../ui/Over";
import { cityDraft, cityName, type CityDraft } from "./city";
import { CityPicker, cityError } from "./CityPicker";
import { MOST_CITIES, countryName, offices, type Choice } from "./directory";
import type { Form } from "./useDirectoryForm";

/** The chosen centres stay separate from the offices the service finds nearby. */
export default function ReviewedCities({
  form: { read, draft, locked, change, reviewing },
}: {
  form: Form & { draft: Choice };
}) {
  const [edit, setEdit] = useState<{ index: number; city: CityDraft }>();
  const [whole, setWhole] = useState(false);
  const centres = read?.nearby?.centres ?? [];
  const circles = draft.circles ?? [];
  const close = () => setEdit(undefined);
  /** Apply only after the person has chosen a city and checked its distance. */
  function choose(index: number, city?: CityDraft) {
    const next = circles.slice();
    if (city?.picked) next[index] = { id: city.picked.id, km: Number(city.km) };
    else next.splice(index, 1);
    change({ circles: next });
    close();
  }
  const duplicate =
    edit &&
    circles.some(
      (circle, i) => i !== edit.index && circle.id === edit.city.picked?.id,
    );
  const invalid = edit && cityError(edit.city);
  return (
    <fieldset className="bare stack s" disabled={locked || reviewing}>
      {circles.length > 0 && (
        <div className="stack s" role="group" aria-label="Cities">
          <strong>Cities</strong>
          <div className="ch-rows">
            {centres.map((city, index) => (
              <div className="stack s" key={index}>
                <strong>{cityName(city)}</strong>
                <div className="ch-row">
                  <span className="grow">Within {city.km} km</span>
                  <TextButton
                    onClick={() => setEdit({ index, city: cityDraft(city) })}
                  >
                    Change
                  </TextButton>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      {circles.length < MOST_CITIES && (
        <div>
          <TextButton
            onClick={() =>
              setEdit({ index: circles.length, city: cityDraft() })
            }
          >
            {circles.length ? "Add another city" : "Choose by distance"}
          </TextButton>
        </div>
      )}
      {!!circles.length && (
        <>
          <div>
            <TextButton onClick={() => setWhole(true)}>
              Choose a whole country
            </TextButton>
            {whole && (
              <Over
                title="Choose a whole country"
                size="slim"
                onClose={() => setWhole(false)}
              >
                <div className="ch-rows">
                  {[
                    ...new Set(
                      read!.directory.items.flatMap((item) =>
                        Object.keys(offices(item)),
                      ),
                    ),
                  ].map((code) => (
                    <div key={code}>
                      <TextButton
                        disabled={locked}
                        onClick={() => {
                          change({
                            country: code,
                            circles: undefined,
                            other_countries: undefined,
                            cities: null,
                          });
                          setWhole(false);
                        }}
                      >
                        {countryName(code)}
                      </TextButton>
                    </div>
                  ))}
                </div>
              </Over>
            )}
          </div>
          <p>
            Unless a source says otherwise, jobs open nationwide and jobs with
            unclear places stay.
          </p>
        </>
      )}
      {edit && (
        <Over title="Choose a city" onClose={close} size="slim">
          <div className="stack">
            <CityPicker
              value={edit.city}
              onChange={(city) => setEdit({ ...edit, city })}
              submitted={!!edit.city.picked}
              unknown="Try another spelling."
            />
            {duplicate && <p>This city is already on the list.</p>}
            {circles.length > 1 && edit.index < circles.length && (
              <TextButton onClick={() => choose(edit.index)}>
                Remove this city
              </TextButton>
            )}
            <div className="foot">
              <Button onClick={close}>Cancel</Button>
              <Button
                main
                disabled={locked || !edit.city.picked || !!invalid || duplicate}
                onClick={() => choose(edit.index, edit.city)}
              >
                See the sources
              </Button>
            </div>
          </div>
        </Over>
      )}
    </fieldset>
  );
}
