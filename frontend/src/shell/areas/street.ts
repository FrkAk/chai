import type { Area } from "../area";

/** Street, and all applications as a list. */
export const street = {
  street: {
    path: "today",
    title: "Street",
    words: "my today home",
    place: "street",
    load: () => import("../../screens/street/StreetPage"),
  },
  applications: {
    path: "applications",
    title: "Applications",
    words: "list sent ready",
    place: "street",
    load: () => import("../../screens/applications/Applications"),
  },
} satisfies Area;
