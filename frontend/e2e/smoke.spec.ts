import { expect, test } from "@playwright/test";

/** E2E smoke: register → dashboard → nav, plus login and the auth guard.
 *
 *  Honest skip: agar frontend ya backend upar nahi hai to yeh suite
 *  SKIP hota hai (reason ke saath) — chup-chaap pass nahi hota.
 *  Har run ka user unique hai (rate-limit + repeat runs safe).
 */
const FE = process.env.E2E_FE_URL ?? "http://localhost:3000";
const API = process.env.E2E_API_URL ?? "http://127.0.0.1:8000/api/v1";
const STAMP = Date.now();

async function up(url: string): Promise<boolean> {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
    return res.ok;
  } catch {
    return false;
  }
}

test.beforeAll(async () => {
  const feUp = await up(`${FE}/`);
  const apiUp = await up(`${API}/health`);
  test.skip(
    !feUp || !apiUp,
    `servers down (frontend=${feUp} backend=${apiUp}) — ` +
      "backend :8000 + frontend :3000 start karke dobara chalayein",
  );
});

test("guard: unauthenticated /dashboard redirects to /login", async ({
  page,
}) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
});

test("register a new workspace through the UI and land on dashboard", async ({
  page,
}) => {
  await page.goto("/register");
  await page.getByLabel("Company / organization name").fill(`E2E Co ${STAMP}`);
  await page.getByLabel("Your full name").fill("E2E Tester");
  await page.getByLabel("Work email").fill(`e2e-${STAMP}@example.com`);
  await page.getByLabel("Password").fill("Str0ng!Passw0rd");
  await page.getByRole("button", { name: "Create workspace free" }).click();

  await expect(page).toHaveURL(/\/dashboard/);
  // nav sidebar render hua = authed shell live hai
  await expect(
    page.getByRole("link", { name: /Command Center/ }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: /Welcome/ })).toBeVisible();
});

test("login with an existing account, then navigate via the nav", async ({
  page,
}) => {
  // account API se banao — yahan LOGIN flow under test hai
  const email = `e2e-login-${STAMP}@example.com`;
  const res = await fetch(`${API}/auth/register`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      organization_name: `E2E Login ${STAMP}`,
      email,
      password: "Str0ng!Passw0rd",
      full_name: "E2E Login",
    }),
    signal: AbortSignal.timeout(15_000),
  });
  expect(res.status, await res.text()).toBe(201);

  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill("Str0ng!Passw0rd");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/dashboard/);
  // nav se ek aur page kholo — poora authed flow kaam karta hai
  await page.getByRole("link", { name: /Workflows/ }).click();
  await expect(page).toHaveURL(/\/dashboard\/workflows/);
  await expect(page.getByRole("heading", { name: "Workflows" })).toBeVisible();

  // naye dedicated pages bhi nav se khulti hain
  await page.getByRole("link", { name: /YouTube/ }).click();
  await expect(page).toHaveURL(/\/dashboard\/youtube/);
  await expect(
    page.getByRole("heading", { level: 1, name: /YouTube/ }),
  ).toBeVisible();

  await page.getByRole("link", { name: /WhatsApp/ }).click();
  await expect(page).toHaveURL(/\/dashboard\/whatsapp/);
  await expect(
    page.getByRole("heading", { level: 1, name: /WhatsApp/ }),
  ).toBeVisible();
});
