import assert from "node:assert/strict";
import { test } from "node:test";
import { conversation } from "../src/screens/ai/talk.ts";

test("the profile and every desk have separate streams, cached answers and drafts", () => {
  const profile = conversation();
  const desk = conversation("profile");
  const other = conversation("a/b");
  assert.equal(profile.url, "/api/v1/career/chat");
  assert.equal(other.url, "/api/v1/applications/a%2Fb/chat");
  assert.equal(desk.draft, "chat-profile");
  for (const key of ["url", "queryKey", "draft"]) {
    assert.notDeepEqual(profile[key], desk[key]);
    assert.notDeepEqual(desk[key], other[key]);
  }
});
