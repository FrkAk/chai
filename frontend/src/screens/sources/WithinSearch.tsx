import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { Over } from "../../ui/Over";
import { part } from "../../shell/part";
import { cityError, cityDraft, within, type CityDraft } from "./city";
import type { SearchCity } from "./names";

const CityPicker = part(
  async () => ({ default: (await import("./CityPicker")).CityPicker }),
  <p role="status">Opening the city picker.</p>,
);

/** Only an explicit pick turns the words of a job search into a distance choice. */
export function WithinSearch({
  city,
  onChange,
}: {
  city?: SearchCity;
  onChange: (city?: SearchCity) => void;
}) {
  const [edit, setEdit] = useState<CityDraft>();
  const close = () => setEdit(undefined);
  return (
    <>
      <p>
        {city && within(city) + " "}
        <TextButton onClick={() => setEdit(cityDraft(city))}>
          {city ? "Change distance" : "Choose by distance"}
        </TextButton>
      </p>
      {edit && (
        <Over title="Choose a city" size="slim" onClose={close}>
          <div className="stack">
            <CityPicker
              value={edit}
              onChange={setEdit}
              submitted={!!edit.picked}
              unknown="Try another spelling or use the place field."
            />
            {city && (
              <TextButton
                onClick={() => {
                  onChange();
                  close();
                }}
              >
                Remove the distance
              </TextButton>
            )}
            <div className="foot">
              <Button onClick={close}>Cancel</Button>
              <Button
                main
                disabled={!edit.picked || !!cityError(edit)}
                onClick={() => {
                  if (edit.picked)
                    onChange({ ...edit.picked, km: Number(edit.km) });
                  close();
                }}
              >
                Use this city
              </Button>
            </div>
          </div>
        </Over>
      )}
    </>
  );
}
