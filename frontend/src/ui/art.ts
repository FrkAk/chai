// The addresses of the pixel art in public/assets/art. The names are those of
// its manifest.json, so a picture costs no JavaScript beyond its name.
import type { Walker } from "./look";

/** The two lights every picture is drawn in. */
export type Light = "dawn" | "day";

/** The buildings, in the order in which new applications get them. */
export const BUILDINGS = [
  "twintowers",
  "townhall",
  "bakery",
  "citygate",
  "stonetower",
  "bayhouse",
  "lighthouse",
  "windworks",
  "kiln",
  "clocktower",
  "gable",
  "office",
  "observatory",
] as const;
export type Building = (typeof BUILDINGS)[number];

/** What a building shows of its application. */
export const STATES = [
  "draft",
  "ready",
  "applied",
  "interview",
  "offer",
  "accepted",
  "closed",
] as const;
export type BuildingState = (typeof STATES)[number];

/** The still pictures around the buildings and on the desk. */
export const SCENES = [
  "background",
  "books",
  "cat",
  "cloud",
  "gull",
  "lamp",
  "maypole",
  "person",
  "simit-cart",
  "sun-moon",
  "tree",
] as const;

/** What moves besides the buildings: four frames side by side. */
export const FILMS = [
  "gull",
  "person",
  "stir",
  "tea",
  "teahouse-open",
  "tram-istanbul",
  "tram-munich",
] as const;

/** The coats of the cats. */
export type Coat = "orange" | "grey" | "white" | "dark";

/** The address of a picture in one light. */
const picture = (name: string, light: Light) =>
  `/assets/art/${name}-${light}.png`;

/** An application's building, standing still. */
export const building = (type: Building, state: BuildingState, light: Light) =>
  picture(`buildings/${type}-${state}`, light);

/** The tea house, standing still. */
export const teahouse = (light: Light) =>
  picture("buildings/teahouse-open", light);

/** The empty plot of a saved job. */
export const plot = (light: Light) => picture("buildings/plot-saved", light);

/** A still picture of the street or the desk. */
export const scene = (name: (typeof SCENES)[number], light: Light) =>
  picture(`scene/${name}`, light);

/** Four frames of the person: the figure they chose, or the one with the red hat. */
export const person = (who: Walker | "", light: Light) =>
  picture(`motion/person${who && `-${who}`}`, light);

/** Whether a building has a film: `film` exists only for these. */
export function moves(type: Building, state: BuildingState) {
  if (state === "offer" || state === "accepted") return true;
  return (
    (state === "applied" || state === "interview") &&
    (type === "kiln" || type === "lighthouse" || type === "windworks")
  );
}

/**
 * A film. Its first frame is exactly the still picture. The one of a cat has a
 * row of four frames for each pose.
 */
export const film = (
  name: (typeof FILMS)[number] | `${Building}-${BuildingState}` | `cat-${Coat}`,
  light: Light,
) => picture(`motion/${name}`, light);
