import { expect, test } from "@playwright/test";

// A shift being closed is left untouched until M-Pesa locks by itself; its PIN brings back the same half-done count.
async function mockApi(page) {
  const organization = { id: 1, name: "Test shop", business_type: "RETAIL", enabled_modules: ["mpesa"], permissions: [] };
  const seen = { open: true, privateReads: 0, readsWhileLocked: 0 };
  const now = Date.now();
  const session = () => ({ locked: false, server_time: now / 1000, expires_at: now / 1000 + 43200, lock_pin_length: 4 });
  const identity = () => ({ authenticated: true, id: 1, username: "owner", roles: ["OWNER"], permissions: ["mpesa.add_mpesatransaction"], organization,
    memberships: [organization], session: session(), access_token: "test", access_expires_in: 43200 });
  const state = () => ({ is_owner: true, blocked_until: null, tries_left: 5, pages: {
    mpesa: { label: "M-Pesa", allowed: true, pin_set: true, pin_length: 4, can_set: true, unlocked: seen.open },
    investments: { label: "Investments", allowed: true, pin_set: true, pin_length: 4, can_set: true, unlocked: false } } });
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const send = (json, status = 200) => route.fulfill({ status, json });
    if (path.endsWith("/auth/csrf/")) return send({ csrfToken: "x" });
    if (/\/auth\/(me|refresh|session)\/$/.test(path)) return send(identity());
    if (path.endsWith("/protected/lock/")) { seen.open = false; return send({ protected: state() }); }
    if (path.endsWith("/protected/unlock/")) { seen.open = true; return send({ protected: state() }); }
    if (path.endsWith("/auth/protected/")) return send({ protected: state() });
    if (path.startsWith("/api/v1/mpesa/") && !path.endsWith("/commission/due/")) {
      if (!seen.open) { seen.readsWhileLocked += 1; return send({ code: "protected_locked", page: "mpesa", detail: "Enter its PIN." }, 403); }
      if (path.endsWith("/mpesa/dashboard/")) return send({ session: { id: 8, opened_at: new Date(now).toISOString() }, cash: "1000", float: "1000", deposits: 0,
        withdrawals: 0, transaction_count: 0, commission: 0, in_operation: { total: 2000, opening: 2000 } });
      if (path.endsWith("/mpesa/analysis/")) return send({ days: [], hours: [], sizes: [], commission_by_kind: [], working_days: 30, unknown: 0 });
      return send([]);
    }
    return send({});
  });
  return seen;
}

test("a shift's count goes on where it was after the page locks by itself", async ({ page }) => {
  await page.clock.install();
  const seen = await mockApi(page);
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto("/admin/mpesa");
  await page.getByRole("button", { name: /Close & reconcile shift/ }).click();
  const float = page.getByLabel(/Float on the line/);
  await float.fill("4321");
  // The form scrolls into view smoothly as it opens; then the person settles at the box they are filling in.
  await page.clock.runFor(2000);
  await page.waitForTimeout(1000);
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(0);
  await page.clock.runFor(4 * 60 * 1000 + 40 * 1000);
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.clock.runFor(60 * 1000);
  await expect(page.getByRole("heading", { name: "Enter your M-Pesa PIN" })).toBeVisible();
  await expect(float).toBeHidden();
  await page.clock.runFor(3 * 60 * 1000);
  expect(seen.readsWhileLocked).toBe(0);
  await page.keyboard.type("4826");
  await expect(float).toBeVisible();
  await expect(float).toHaveValue("4321");
  await expect(float).toBeFocused();
  await page.clock.runFor(1500);
  await page.waitForTimeout(1000);
  expect(Math.abs(await page.evaluate(() => window.scrollY) - before)).toBeLessThan(5);
});
