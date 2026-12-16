import { describe as suite, expect, it } from "vitest";
import type { ActivityEntry } from "../api.ts";
import { describe } from "./activity.ts";

const entry = (changes: Partial<ActivityEntry>): ActivityEntry => ({
  id: 1,
  user_id: 1,
  user_name: "Sam",
  action: "created",
  object_type: "chart",
  object_id: 2,
  object_name: "Revenue",
  detail: null,
  created_at: "2026-12-08T10:00:00Z",
  ...changes,
});

suite("activity lines", () => {
  it("reads like a sentence", () => {
    expect(describe(entry({}))).toBe("Sam created chart Revenue");
    expect(describe(entry({ action: "shared", object_type: "dashboard", object_name: "Sales", detail: "public link" }))).toBe(
      "Sam shared dashboard Sales (public link)",
    );
    expect(describe(entry({ object_type: "member", object_name: "Ana", detail: "viewer" }))).toBe("Sam added Ana as viewer");
    expect(describe(entry({ action: "deleted", object_type: "member", object_name: "Ana", detail: "editor" }))).toBe("Sam removed Ana (editor)");
    expect(describe(entry({ action: "changed", object_type: "project", object_name: "Team B", detail: "renamed from Team" }))).toBe(
      "Sam changed the project (renamed from Team)",
    );
    expect(
      describe(entry({ action: "sent", object_type: "schedule", user_name: "Vita", object_name: "Morning sales", detail: "Sent to 2 people." })),
    ).toBe("Vita sent schedule Morning sales (Sent to 2 people.)");
  });
});
