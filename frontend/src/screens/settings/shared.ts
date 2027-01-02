// What other parts need of the settings. Some of it loads with the first screen,
// so the rest stays in model.ts.

/** The pages of the settings, in their order. The first opens by itself. */
export const SECTIONS = [
  { id: "preparation", label: "AI" },
  { id: "mobile", label: "Mobile" },
  { id: "data", label: "Your data" },
  { id: "account", label: "Password and look" },
  { id: "advanced", label: "Job sites and version" },
  { id: "agents", label: "Connections" },
] as const;
export type SectionId = (typeof SECTIONS)[number]["id"];

/** The page that an address names, or the first. */
export const sectionOf = (value: string | null) =>
  SECTIONS.find(({ id }) => id === value) ?? SECTIONS[0];

/** The project's repository, where help is asked for. */
export const REPOSITORY = "https://github.com/FrkAk/chai";

/** Where a problem is reported. */
export const NEW_ISSUE = `${REPOSITORY}/issues/new/choose`;

/** The address the CLI uses unless CHAI_URL says another. */
export const DEFAULT_ORIGIN = "http://127.0.0.1:24240";
