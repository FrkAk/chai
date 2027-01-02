// The desk.
import { expect, type Page } from "../fixtures";
import { program, showAi } from "../matching";
import { proposal, run, showControls, showWriting } from "../desk";
import { first, settledScreen, type Address, type Screen } from "./screen";

/** A CV on its way, or one waiting for a decision, with a PDF from the demo. */
async function writing(page: Page, review: boolean) {
  const id = await first(
    page,
    "/applications?stage=ready&sort=priority&limit=1",
  );
  await showWriting(page, id, review ? await proposal(page, id) : run(id));
  return `applications/${id}?look=writing`;
}

/** An application still missing a paper. */
const unfinished = async (page: Page) =>
  `applications/${await first(page, "/applications?stage=shortlisted&needs=documents&limit=1")}`;

export const pages: Address[] = [
  unfinished,
  async (page) =>
    `applications/${await first(page, "/applications?stage=ready&limit=1")}?look=cv`,
  (page) => writing(page, false),
  (page) => writing(page, true),
  "desk",
  async (page) =>
    `applications/${await first(page, "/applications?stage=ready&limit=1")}`,
  async (page) =>
    `applications/${await first(page, "/applications?stage=ready&limit=1")}?tab=details`,
];

/** Give the width loop a second group as the desk gains more pages. */
export const sentPages: Address[] = [
  ...["applied", "offer", "closed"].map(
    (stage) => async (page: Page) =>
      `applications/${await first(page, `/applications?stage=${stage}&limit=1`)}`,
  ),
  async (page) =>
    `applications/${await first(page, "/applications?stage=interview&limit=1")}?tab=timeline`,
];

export const screens: Screen[] = [
  ...(["choose", "preview", "without-photo", "large"] as const).map(
    (step): Screen => ({
      name: `desk-cv-language-${step}`,
      sheet: true,
      route: async (page) => {
        const id = await first(
          page,
          "/applications?company=Tessellate%20Maps&limit=1",
        );
        const shown = await showWriting(page, id);
        shown.photo = step === "preview";
        await showAi(page, { claude: program("signed_in", { plan: "Max" }) });
        return `applications/${id}`;
      },
      async open(page) {
        await page
          .getByRole("button", { name: "Let chai put it together" })
          .click();
        const may = page.getByRole("dialog");
        if (step !== "choose") {
          await expect(
            may.getByRole("button", { name: "Make it" }),
          ).toBeEnabled();
          if (step === "preview")
            await may.getByRole("button", { name: "See what goes" }).click();
          if (step === "large") {
            await may.getByRole("button", { name: "See it large" }).click();
            await expect(
              page.getByRole("button", { name: "Use this look" }),
            ).toBeVisible();
          }
        } else {
          await may.getByRole("button", { name: "Another language" }).click();
          await expect(
            may.getByText("Choose a language to continue."),
          ).toBeVisible();
        }
      },
    }),
  ),
  {
    name: "application-chat",
    route: async (page) =>
      `applications/${await first(page, "/applications?company=Larchmont%20Bank&limit=1")}`,
    sheet: true,
    open: async (page) => {
      await page.getByRole("tab", { name: "Chai", exact: true }).click();
      await expect(
        page.getByRole("region", { name: "Messages" }),
      ).toContainText("One month to the end of a month.");
    },
  },
  {
    name: "application-shortlisted",
    route: unfinished,
    open: settledScreen,
  },
  {
    name: "application-question",
    route: unfinished,
    sheet: true,
    open: async (page) => {
      await page.getByRole("button", { name: "Add a question" }).click();
      await page
        .getByRole("textbox", { name: "Their question" })
        .fill("What is your notice period?");
      await page.getByLabel("Character limit").fill("150");
    },
  },
  {
    name: "application-answer-fact",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=shortlisted&needs=documents&sort=priority&limit=1")}`,
    sheet: true,
    open: async (page) => {
      await page
        .getByRole("button", { name: "Change: When can you start?" })
        .click();
      await page.getByText("Facts about me", { exact: true }).click();
      await expect(page.getByText("Replace my answer").first()).toBeVisible();
    },
  },
  {
    name: "application-writing",
    route: (page) => writing(page, false),
    open: settledScreen,
  },
  {
    name: "application-changes",
    route: (page) => writing(page, true),
    open: settledScreen,
  },
  {
    name: "application-edit-line",
    route: (page) => writing(page, true),
    open: async (page) => {
      await page.getByText("Add a competency", { exact: true }).click();
      await expect(
        page.getByRole("textbox", { name: "Your own words" }),
      ).toBeVisible();
    },
  },
  {
    name: "application-document-preview",
    route: async (page) =>
      `applications/${await first(page, "/applications?company=Carbon%20Ledger%20Foundation&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      await page.getByRole("link", { name: "Look at your CV" }).click();
      await expect(
        page.getByRole("tab", { name: /^To look at/ }),
      ).toBeVisible();
      await settledScreen(page);
    },
  },
  {
    name: "application-answers",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=shortlisted&needs=documents&sort=priority&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      await expect(page.getByText("No answer yet")).toBeVisible();
    },
  },
  {
    name: "ready",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=ready&sort=priority&limit=1")}`,
    open: settledScreen,
    wide: true,
  },
  {
    name: "ready-text",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=ready&sort=priority&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      const tab = page.getByRole("tab", { name: "CV" });
      if (await tab.isVisible()) await tab.click();
      await page
        .getByRole("group", { name: "Show the CV as" })
        .getByRole("button", { name: "Text" })
        .click();
    },
  },
  {
    name: "application-after-mark-applied",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=ready&sort=priority&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      // The stamp ignores a press in the first 500 ms of a desk.
      await page.waitForTimeout(600);
      await page
        .getByRole("button", { name: "Stamp “Applied”" })
        .filter({ visible: true })
        .first()
        .click();
      await expect(page.getByText(/^Applied to/)).toBeVisible();
      await settledScreen(page);
    },
  },
  {
    name: "application-applied",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=interview&limit=1")}`,
    open: settledScreen,
    wide: true,
  },
  {
    // The interview brief the agent saved as a note on the application.
    name: "application-brief",
    route: async (page) =>
      `applications/${await first(page, "/applications?company=Freightwise&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      await expect(page.getByText("They want to talk.").first()).toBeVisible();
    },
  },
  {
    name: "application-record-reply",
    route: async (page) =>
      `applications/${await first(page, "/applications?stage=applied&limit=1")}`,
    open: async (page) => {
      await settledScreen(page);
      await showControls(page);
      await page
        .getByRole("group", { name: "Stamp it" })
        .getByRole("button", { name: "Interview" })
        .click();
      await expect(page.locator("dialog[open]")).toBeVisible();
    },
  },
];
