import { test, expect } from "./fixtures";
import { hold } from "./ads";
import { attachSource, call, go, settled } from "./session";
import { proposal, showWriting, tab } from "./desk";

// A snapshot of a trace runs a script in every frame. In the viewer's frame Chrome
// takes that for a press by the person, and then lets the viewer have the keyboard.
test.use({ trace: { mode: "retain-on-failure", snapshots: false } });

test("a late PDF cannot take the next letters of the CV opening", async ({
  page,
}) => {
  await go(page, "today");
  const job = await call(page, "/jobs", "POST", {
    title: "Data engineer",
    company: "Example Labs",
    posting: "Build reliable services with a small team.",
  });
  const started = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: job.id }],
  });
  const { id } = started.items[0].result;
  const document = await call(page, "/documents", "POST", {
    application_id: id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await attachSource(page, document.id, "Alex Morgan, data engineer.", "cv");
  await showWriting(page, id, await proposal(page, id));
  const file = hold();
  const request = page.waitForRequest("**/files/*/content");
  await page.route("**/files/*/content", async (route) => {
    await file.held;
    // The viewer may open its own dialog when a download is cut short.
    await route.fulfill({ contentType: "application/pdf", body: "%PDF-1.4" });
  });
  try {
    await go(page, `applications/${id}?look=writing`);
    await tab(page, "CV");
    await request;
    await tab(page, "Changes");
    await page.getByText("Developer in logistics.", { exact: true }).click();
    const field = page.getByRole("textbox", { name: "Change this line" });
    await field.fill("");
    // Given back a moment later, the keyboard has already lost a letter now and then.
    await field.evaluate((box) =>
      box.addEventListener("blur", () => (box.dataset.left = "")),
    );
    await page.keyboard.type("An");
    file.release();
    await page.keyboard.type(" engineer on the team", { delay: 35 });
    await settled(page);
    await expect(field).toBeFocused();
    await expect(field).toHaveValue("An engineer on the team");
    await expect(field).not.toHaveAttribute("data-left");
  } finally {
    file.release();
    await page.unrouteAll({ behavior: "wait" });
  }
});
