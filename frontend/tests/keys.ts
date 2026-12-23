import type { Page } from "./fixtures";

/** Keys in every state, answered instead of those of the server. */
export async function showKeys(page: Page) {
  const key = (name: string, more: Record<string, unknown>) => ({
    id: name,
    name,
    kind: "agent",
    scope: null,
    state: "active",
    created_at: "2026-12-22T09:00:00Z",
    expires_at: "2027-01-21T09:00:00Z",
    last_used_at: null,
    ...more,
  });
  const items = [
    key("chai match", { scope: "matching" }),
    key("A script", {
      state: "expired",
      created_at: "2026-11-01T09:00:00Z",
      expires_at: "2026-12-01T09:00:00Z",
    }),
    key("Codex on my computer", { state: "ended", kind: "owner" }),
  ];
  await page.route("**/api/v1/tokens", (route) =>
    route.fulfill({ json: { total: items.length, items } }),
  );
}
