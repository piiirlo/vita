import { describe, expect, it } from "vitest";
import { REPORT_FORMATS, RUN_LABELS, formProblem, newSchedule, parseEmails, toPayload } from "./scheduleForm.ts";

const dashboard = { type: "dashboard", id: 4, name: "Sales", projectId: 2 } as const;

describe("schedule form", () => {
  it("starts a report weekly on Monday at 08:00 in the given timezone, sent to me", () => {
    const s = newSchedule("report", dashboard, 7, "Africa/Casablanca");
    expect(s).toMatchObject({
      kind: "report",
      name: "Sales",
      dashboard_id: 4,
      chart_id: null,
      frequency: "weekly",
      weekdays: [1],
      time_of_day: "08:00",
      timezone: "Africa/Casablanca",
      recipient_user_ids: [7],
      include_csv: true,
    });
  });

  it("starts an alert hourly and a SQL alert with a query to finish", () => {
    const chart = newSchedule("alert", { type: "chart", id: 9, name: "Orders", projectId: 2 }, 7);
    expect([chart.name, chart.frequency, chart.every_minutes]).toEqual(["Orders alert", "every", 60]);
    const sql = newSchedule("alert", { type: "sql", projectId: 2 }, null);
    expect(formProblem(sql)).toBe("Pick a connection for the SQL.");
    expect(formProblem({ ...sql, connection_id: 1, recipient_user_ids: [] })).toBe("Add at least one recipient.");
  });

  it("parses typed addresses and flags bad ones", () => {
    expect(parseEmails("A@x.com, b@y.org;  a@x.com\nc@z.net")).toEqual(["a@x.com", "b@y.org", "c@z.net"]);
    const s = { ...newSchedule("report", dashboard, null), recipient_emails: ["nope"] };
    expect(formProblem(s)).toBe("Not an email address: nope");
  });

  it("keeps only the fields of the chosen frequency", () => {
    const s = newSchedule("report", dashboard, 7);
    expect(formProblem({ ...s, weekdays: [] })).toBe("Pick at least one day of the week.");
    const daily = toPayload({ ...s, frequency: "daily", weekdays: [3, 1] });
    expect([daily.weekdays, daily.day_of_month, daily.every_minutes]).toEqual([[], null, null]);
    const weekly = toPayload({ ...s, weekdays: [5, 1, 5] });
    expect(weekly.weekdays).toEqual([1, 5]);
    expect(toPayload({ ...s, frequency: "monthly", day_of_month: 31 }).day_of_month).toBe(31);
  });

  it("sends images in the email by default; PDF and data only are the other choices", () => {
    const s = newSchedule("report", dashboard, 7);
    expect([s.format, s.include_csv]).toEqual(["images", true]);
    expect(REPORT_FORMATS.map((f) => f.label)).toEqual(["Images in the email", "PDF of the dashboard", "Data only (CSV)"]);
    expect(toPayload({ ...s, format: "pdf" }).format).toBe("pdf");
    expect(RUN_LABELS.queued).toBe("Queued");
  });
});
