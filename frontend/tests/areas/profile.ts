import { offerReading, oneJob, typeTwice } from "../cv";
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

/** A drawn portrait on a wide canvas, ready to crop. */
export async function choosePhoto(page: Page) {
  await press(page, "Add a photo");
  const encoded = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 720;
    canvas.height = 540;
    const c = canvas.getContext("2d")!;
    c.fillStyle = "#badde3";
    c.fillRect(0, 0, 720, 540);
    /** A face, shoulders and glasses made from circles. */
    function disk(x: number, y: number, r: number, color: string) {
      c.fillStyle = color;
      c.beginPath();
      c.arc(x, y, r, 0, 2 * Math.PI);
      c.fill();
    }
    disk(360, 606, 220, "#22455c");
    disk(360, 215, 147, "#192839");
    disk(360, 274, 120, "#d79469");
    disk(325, 99, 68, "#192839");
    disk(392, 103, 54, "#192839");
    for (const x of [310, 410]) {
      disk(x, 250, 42, "#192839");
      disk(x, 250, 34, "#d79469");
      disk(x, 250, 9, "#192839");
    }
    c.fillRect(350, 246, 20, 8);
    c.strokeStyle = "#813f36";
    c.lineWidth = 7;
    c.beginPath();
    c.arc(360, 305, 40, 0.2, Math.PI - 0.2);
    c.stroke();
    return canvas.toDataURL("image/jpeg").split(",")[1];
  });
  await page.getByLabel("Choose photo", { exact: true }).setInputFiles({
    name: "portrait.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from(encoded, "base64"),
  });
  await expect(page.getByRole("button", { name: "Keep photo" })).toBeVisible();
}

export const screens: Screen[] = [
  { name: "profile-photo", route: "profile", sheet: true, open: choosePhoto },
  ...(["with-photo", "remove-photo"] as const).map((state): Screen => ({
    name: `profile-${state}`,
    route: "profile",
    sheet: state === "remove-photo",
    open: async (page) => {
      await choosePhoto(page);
      await press(page, "Keep photo");
      await expect(
        page.getByRole("button", { name: "Change photo" }),
      ).toBeVisible();
      if (state === "remove-photo") {
        await press(page, "Change photo");
        await press(page, "Remove photo");
      }
    },
  })),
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
  ...[false, true].map((naming): Screen => ({
    name: `profile-one-job${naming ? "-names" : ""}`,
    route: "profile",
    prepare: typeTwice,
    open: async (page) => {
      await oneJob(page).scrollIntoViewIfNeeded();
      if (naming) await press(page, "Yes, one job");
    },
  })),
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
