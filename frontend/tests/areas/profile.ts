import { offerReading } from "../cv";
// Profile, how the papers look and are written, and what I look for.
import { expect, type Page } from "../fixtures";
import { call, connected } from "../session";
import { program, showAi } from "../matching";
import { first, SAMPLE_CV, type Address, type Screen } from "./screen";

const press = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).click();

/** The page of the code of the look that is used for CVs. */
const usedLook: Address = async (page) => {
  const { items } = await call(page, "/templates?kind=cv&limit=200");
  const { id } = items.find((look: { is_default: boolean }) => look.is_default);
  return `templates/${id}`;
};

export const pages: Address[] = [
  "profile",
  "profile/facts",
  async (page) =>
    `profile/facts?entry=${await first(page, "/career/entries?limit=1")}`,
  "profile/import",
  "profile/questions",
  "preferences",
  "preferences/writing",
  "templates",
  usedLook,
];

export const screens: Screen[] = [
  { name: "profile", route: "profile", wide: true },
  {
    name: "profile-skill",
    route: "profile",
    sheet: true,
    open: async (page) => {
      await press(page, "Where you used Python");
      await expect(
        page.getByRole("dialog", { name: "Where you used Python" }),
      ).toBeVisible();
    },
  },
  {
    name: "profile-chat",
    route: "profile",
    sheet: true,
    prepare: async (page) => {
      await showAi(page, { codex: program() });
    },
    open: async (page) => {
      await press(page, "Chat with chai");
      await expect(
        page.getByRole("region", { name: "Messages" }),
      ).toBeVisible();
    },
  },
  {
    name: "profile-long-message",
    route: "profile",
    sheet: true,
    prepare: async (page) => {
      await showAi(page, { codex: program() });
    },
    open: async (page) => {
      await press(page, "Chat with chai");
      await page
        .getByRole("textbox", { name: "Write to chai" })
        .fill("I built APIs and worked on the repair log.\n".repeat(450));
    },
  },
  { name: "profile-empty", route: "profile", workspace: "empty" },
  {
    name: "profile-edit-me",
    sheet: true,
    route: "profile",
    open: async (page) => {
      await press(page, "Edit about me");
      await page
        .getByLabel("What I am")
        .fill("Backend engineer, payments and APIs");
    },
  },
  {
    name: "profile-edit-entry",
    sheet: true,
    route: "profile",
    open: (page) => press(page, "Edit Backend engineer"),
  },
  {
    name: "profile-add-entry",
    sheet: true,
    route: "profile",
    open: (page) => press(page, "Add work"),
  },
  {
    name: "profile-edit-skills",
    sheet: true,
    route: "profile",
    open: (page) => press(page, "Edit skills"),
  },
  { name: "profile-facts", route: "profile/facts" },
  { name: "profile-questions", route: "profile/questions" },
  {
    name: "profile-import-allow",
    route: "profile/import",
    workspace: "empty",
    prepare: async (page) => {
      await showAi(page, { claude: program() });
    },
    open: async (page) => {
      await page.getByLabel("The text of your CV").fill(SAMPLE_CV);
      await press(page, "Go on");
      await expect(
        page.getByRole("button", { name: "Allow and read once" }),
      ).toBeVisible();
    },
  },
  {
    name: "profile-import",
    prepare: (page) =>
      offerReading(page, [
        {
          kind: "experience",
          title: "Platform engineer",
          organization: "Example Grid",
          facts: [
            {
              id: "1.1",
              text: "Ran the on-call rotation for four teams.",
              lines: [1],
              missing: false,
            },
          ],
        },
      ]),
    route: "profile/import",
    workspace: "empty",
    open: async (page) => {
      await page.getByLabel("The text of your CV").fill(SAMPLE_CV);
      await press(page, "Go on");
      await press(page, "Allow and read once");
      await expect(page.getByText("Nothing is kept until")).toBeVisible();
    },
  },
  {
    name: "preferences",
    route: "preferences",
    wide: true,
  },
  { name: "preferences-empty", route: "preferences", workspace: "empty" },
  {
    name: "preferences-writing",
    route: "preferences/writing",
  },
  {
    name: "preferences-earlier-list",
    route: async (page) => {
      const agent = await connected(page, "Codex on my laptop");
      const { sections } = await call(page, "/preferences");
      const facts = sections.find(
        (item: { section: string }) => item.section === "facts",
      );
      await agent("/preferences/facts", "PUT", {
        expected_version: facts.version,
        items: [{ text: "I can start in March 2027" }, ...facts.items.slice(1)],
      });
      return "preferences/writing";
    },
    open: async (page) => {
      await page.getByText(/Codex on my laptop changed this list/).click();
    },
  },
  {
    name: "preferences-editing",
    route: "preferences/writing",
    open: async (page) => {
      await page
        .getByRole("list", { name: "Writing rules" })
        .getByRole("button", { name: /^Change/ })
        .nth(2)
        .click();
      await expect(
        page.getByRole("textbox", { name: "Sentence" }),
      ).toBeFocused();
    },
  },
  { name: "templates", route: "templates" },
  { name: "templates-source", route: usedLook },
  { name: "templates-empty", route: "templates", workspace: "empty" },
];
