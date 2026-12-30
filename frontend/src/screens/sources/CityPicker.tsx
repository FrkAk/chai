import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call } from "../../api/client";
import { TextButton } from "../../ui/Button";
import { Field, Input } from "../../ui/Field";
import { useSettled } from "../../ui/useSettled";
import { cityName, cityDraft, type CityDraft } from "./city";

/** What must be fixed before the page can use this choice. */
export function cityError({ text, picked, km }: CityDraft) {
  if (text.trim() && !picked)
    return "Choose a city from the list or clear the city.";
  if (picked && (!/^\d+$/.test(km) || Number(km) > 200))
    return "Give a whole number from 0 to 200 km.";
}

/** Look up cities locally and keep the distance while changing the centre. */
export function CityPicker({
  value,
  onChange,
  submitted,
  unknown,
}: {
  value: CityDraft;
  onChange: (next: CityDraft) => void;
  submitted: boolean;
  unknown: string;
}) {
  const { text, km, picked } = value;
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState(false);
  const typed = picked ? "" : text.trim();
  const query = useSettled(typed, 200);
  const ready = !!typed && typed === query && typed.length <= 150;
  const results = useQuery({
    queryKey: ["places", query],
    enabled: ready,
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/collection", {
            params: { query: { place: query } },
            signal,
          }),
        )
      ).places ?? [],
  });
  const places = ready ? (results.data ?? []) : [];
  const error = submitted && cityError(value);
  return (
    <div className="stack s">
      <div className="ch-row">
        <div className="grow">
          <Field label="City" error={!picked && error}>
            <Input
              ref={input}
              data-focus=""
              autoComplete="off"
              maxLength={150}
              value={text}
              onChange={(event) => {
                setMore(false);
                onChange({ text: event.target.value, km });
              }}
              onKeyDown={(event) => {
                if (
                  event.key === "ArrowDown" ||
                  (event.key === "Enter" && typed)
                ) {
                  event.preventDefault();
                  list.current?.querySelector("button")?.focus();
                }
              }}
            />
          </Field>
        </div>
        <div style={{ flex: "0 0 108px" }}>
          <Field label="Within (km)" error={!!picked && error}>
            <Input
              inputMode="numeric"
              value={km}
              onChange={(event) =>
                onChange({ ...value, km: event.target.value })
              }
            />
          </Field>
        </div>
      </div>
      {picked && <p className="any">{cityName(picked)}</p>}
      {text && (
        <div>
          <TextButton
            onClick={() => {
              onChange(cityDraft());
              input.current?.focus();
            }}
          >
            Clear city
          </TextButton>
        </div>
      )}
      {!!typed && typed.length <= 150 && (
        <div aria-live="polite">
          {ready && results.isError ? (
            <p>
              Chai could not look up the city.{" "}
              <TextButton onClick={() => void results.refetch()}>
                Try again
              </TextButton>
            </p>
          ) : !ready || results.isPending ? (
            "Looking for cities…"
          ) : !places.length ? (
            <p>Chai could not find this town. {unknown}</p>
          ) : (
            <div className="stack s">
              <strong className="any">
                {places.length === 1 ? "Is this the city?" : "Which city?"}
              </strong>
              <div
                className="ch-rows"
                ref={list}
                onKeyDown={(event) => {
                  const buttons = Array.from(
                    event.currentTarget.querySelectorAll("button"),
                  );
                  const at = buttons.indexOf(event.target as HTMLButtonElement);
                  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                    event.preventDefault();
                    const next = at + (event.key === "ArrowDown" ? 1 : -1);
                    if (next < 0) input.current?.focus();
                    else buttons[next]?.focus();
                  }
                }}
              >
                {places.slice(0, more ? places.length : 4).map((city) => (
                  <div key={city.id}>
                    <TextButton
                      autoFocus={more && city === places[4]}
                      className="any"
                      onClick={() => {
                        onChange({ text: city.name, km, picked: city });
                        input.current?.focus();
                      }}
                    >
                      {cityName(city)}
                    </TextButton>
                  </div>
                ))}
              </div>
              {!more && places.length > 4 && (
                <div>
                  <TextButton onClick={() => setMore(true)}>
                    Show more cities
                  </TextButton>
                </div>
              )}
            </div>
          )}
        </div>
      )}
      <p className="ch-soft">
        Chai measures in a straight line from the city centre.
      </p>
    </div>
  );
}
