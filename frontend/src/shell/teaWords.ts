// What stands under the sentence while the AI works. A person sees it, a screen
// reader does not. None sounds like something the AI could really be doing.
export const WORDS = [
  "Brewing",
  "Stirring",
  "Pouring tea",
  "Warming the glasses",
  "Carrying the tray",
  "Wiping the table",
  "Warming a pretzel",
  "Humming quietly",
  "Sweeping the snow",
  "Feeding the cat",
  "Following the cat",
  "Winding the clock",
  "Waving at the tram",
  "Sharpening a pencil",
  "Opening the shutters",
  "Watering the tulips",
];

let last: string | undefined;

/** One of them by chance, never the one before, also after a rest. */
export function anotherWord() {
  const others = WORDS.filter((word) => word !== last);
  last = others[Math.floor(Math.random() * others.length)];
  return last;
}
