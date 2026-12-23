// Every area, for the checks that visit every page and the pictures of them.
import type { Page } from "../fixtures";
import { go, settled } from "../session";
import { screens as desk, pages as deskPages, sentPages } from "./desk";
import { screens as frame, pages as framePages } from "./frame";
import { screens as jobs, pages as jobsPages } from "./jobs";
import { screens as profile, pages as profilePages } from "./profile";
import type { Address } from "./screen";
import { screens as settings, pages as settingsPages } from "./settings";
import { screens as street, pages as streetPages } from "./street";

export const PAGES = {
  Street: streetPages,
  Desk: deskPages,
  "Desk: sent and closed": sentPages,
  Jobs: jobsPages,
  Profile: profilePages,
  Settings: settingsPages,
  "The frame": framePages,
};

export const SCREENS = [
  ...frame,
  ...street,
  ...desk,
  ...jobs,
  ...profile,
  ...settings,
];

/** Open a page as a reader who arrives at its address; its hash. */
export async function arrive(page: Page, address: Address) {
  // The first page of a test has no workspace to ask yet.
  if (page.url() === "about:blank") await page.goto("/");
  const hash = typeof address === "string" ? address : await address(page);
  await page.goto("about:blank");
  await go(page, hash);
  await settled(page);
  return hash;
}
