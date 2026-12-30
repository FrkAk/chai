import type { Area } from "../area";

/** Settings, where jobs come from, and the first steps. */
export const settings = {
  sources: {
    path: "sources",
    title: "Where jobs come from",
    words: "sources collection",
    place: "jobs",
    load: () => import("../../screens/sources/Where"),
  },
  reviewed: {
    path: "sources/reviewed",
    title: "Reviewed sources",
    words: "directory catalogue",
    place: "jobs",
    parent: "sources",
    load: () => import("../../screens/sources/ReviewedSources"),
  },
  source: {
    path: "sources/add",
    title: "Add a source",
    place: "jobs",
    parent: "sources",
    load: () => import("../../screens/sources/AddSource"),
  },
  names: {
    path: "sources/names",
    title: "Names of your work",
    words: "search job titles",
    place: "jobs",
    parent: "sources",
    load: () => import("../../screens/sources/JobTitles"),
  },
  settings: {
    path: "settings",
    title: "Settings",
    words:
      "account password look theme ai claude codex antigravity google harnesses programs connections scripts api agents keys tokens your data backup restore job sites version advanced",
    place: "more",
    load: () => import("../../screens/settings/Settings"),
  },
  setup: {
    path: "setup",
    title: "First steps",
    words: "set up guide",
    place: "street",
    parent: "street",
    load: () => import("../../screens/setup/Setup"),
  },
} satisfies Area;
