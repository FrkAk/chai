import { test, expect } from "./fixtures";

// The look script runs in <head>, before the stylesheet and the modules. The
// page loads it here because no screen uses the new look yet.
for (const [scheme, kept, theme] of [
  ["dark", null, "dark"],
  ["light", "dark", "dark"],
  ["dark", "light", "light"],
] as const)
  test(`the page is ${theme} before any module runs: ${scheme} computer, ${kept ?? "no"} choice`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.addInitScript((look) => {
      if (look) localStorage.setItem("chai-look", look);
    }, kept);
    await page.route("**/assets/*.js", (route) =>
      route.request().url().endsWith("/assets/look.js")
        ? route.continue()
        : route.abort(),
    );
    await page.route("/", async (route) => {
      const response = await route.fetch();
      const body = (await response.text()).replace(
        "<head>",
        '<head><script src="/assets/look.js"></script>',
      );
      await route.fulfill({ response, body });
    });
    await page.goto("/", { waitUntil: "commit" });
    const root = page.locator("html");
    await expect(root).toHaveAttribute("data-theme", theme);
    await expect(root).toHaveAttribute("data-motion", "moving");
    await expect(page.locator("#root")).toBeEmpty();
  });
