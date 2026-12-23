// The frame and its own pages and sheets.
import { expect } from "../fixtures";
import { showChecks } from "../matching";
import type { Address, Screen } from "./screen";

export const pages: Address[] = ["more", "no-such-page"];

export const screens: Screen[] = [
  { name: "more", route: "more" },
  {
    name: "more-ai-needs-you",
    route: "more",
    prepare: async (page) => {
      await showChecks(page, "account_changed");
    },
  },
  { name: "nothing-here", route: "no-such-page" },
  {
    name: "search",
    route: "today",
    open: async (page) => {
      await page.keyboard.press("/");
      const search = page.getByRole("dialog", { name: "Search" });
      await search.getByRole("combobox").fill("backend");
      await expect(
        search.getByRole("group", { name: "Jobs" }).getByRole("option"),
      ).not.toHaveCount(0);
    },
  },
  {
    name: "shortcuts",
    route: "today",
    open: async (page) => {
      await page.keyboard.press("?");
      await expect(page.locator("dialog[open]")).toBeVisible();
    },
  },
];
