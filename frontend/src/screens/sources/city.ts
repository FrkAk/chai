import type { Schema } from "../../api/client";

type City = Schema<"City">;
export type CityDraft = { text: string; km: string; picked?: City };

/** A suggestion is never a choice until the person picks it. */
export function cityDraft(saved?: Schema<"SearchCity"> | null): CityDraft {
  if (!saved) return { text: "", km: "30" };
  const { km, ...picked } = saved;
  return { text: picked.name, km: String(km), picked };
}

/** Show the country even when there is no state. */
export const cityName = (city: City) =>
  [city.name, city.state, city.country].filter(Boolean).join(", ") +
  (city.hint ? " (" + city.hint + ")" : "");

/** The distance and the exact place chosen in First steps. */
export const within = (city: Schema<"SearchCity">) =>
  `Within ${city.km} km of ${cityName(city)}`;

/** What must be fixed before the page can use this choice. */
export function cityError({ text, picked, km }: CityDraft) {
  if (text.trim() && !picked)
    return "Choose a city from the list or clear the city.";
  if (picked && (!/^\d+$/.test(km) || Number(km) > 200))
    return "Give a whole number from 0 to 200 km.";
}
