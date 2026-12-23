import type { Area } from "../area";

/** The desk: one application at a time. */
export const desk = {
  desk: {
    path: "desk",
    title: "Desk",
    words: "cv ready to send letter",
    place: "desk",
    load: () => import("../../screens/desk/Desk"),
  },
  application: {
    path: "applications/:id",
    title: "Application",
    place: "desk",
    parent: "applications",
    load: () => import("../../screens/desk/Application"),
  },
} satisfies Area;
