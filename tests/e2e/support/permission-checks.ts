// Post-deploy department isolation and authorization checks (SEC-02, SEC-06, AUTH-14). Model-free,
// read-only: the only write is selecting departments on the caller's own session.
//
// Needs a page whose Demo session already exists (no extra Demo start) and the seeded documents
// (apps/api/src/knowserve_api/seed/specs.py, `python -m knowserve_api.seed.documents`). They are
// found by title in a department that may read them; no document id is assumed. A missing seed
// document fails the check, so it cannot pass by finding nothing.
import { expect, type APIRequestContext, type APIResponse, type Page } from '@playwright/test';

/** One seeded restricted document, a department that may read it and one that may not. */
const RESTRICTED = [
  { title: 'Contract Review Checklist (sample)', allowed: 'sales', denied: 'finance' },
  { title: 'Incident Runbook (sample)', allowed: 'engineering', denied: 'finance' },
  { title: 'Budget Planning Guide (sample)', allowed: 'finance', denied: 'sales' },
] as const;

async function expectError(response: APIResponse, status: number, code: string, what: string) {
  expect(response.status(), what).toBe(status);
  const body = (await response.json()) as { error: { code: string } };
  expect(body.error.code, what).toBe(code);
}

export async function checkDepartmentIsolation(page: Page, baseUrl: string): Promise<void> {
  const api = `${baseUrl}/api/v1`;
  const origin = new URL(baseUrl).origin;
  const request: APIRequestContext = page.request; // shares the page's session cookie

  const me = await request.get(`${api}/auth/me`);
  expect(me.status(), 'the shared session must be signed in').toBe(200);
  const identity = (await me.json()) as {
    csrf_token: string;
    active_department: { slug: string } | null;
  };
  const listed = await request.get(`${api}/departments`);
  expect(listed.status()).toBe(200);
  const { departments } = (await listed.json()) as {
    departments: { id: string; slug: string }[];
  };

  async function select(slug: string): Promise<void> {
    const department = departments.find((d) => d.slug === slug);
    expect(department, `department ${slug}`).toBeDefined();
    const response = await request.put(`${api}/session/department`, {
      headers: { Origin: origin, 'X-CSRF-Token': identity.csrf_token },
      data: { department_id: department!.id },
    });
    expect(response.status(), `select ${slug}`).toBe(200);
  }

  /** Ids the active department's library lists under this title (server-side title filter). */
  async function idsByTitle(title: string): Promise<string[]> {
    const response = await request.get(`${api}/documents`, { params: { q: title, limit: 50 } });
    expect(response.status(), `list "${title}"`).toBe(200);
    const { items } = (await response.json()) as { items: { id: string; title: string }[] };
    return items.filter((item) => item.title === title).map((item) => item.id);
  }

  for (const { title, allowed, denied } of RESTRICTED) {
    // Positive control: the document exists and the permitted department can open it.
    await select(allowed);
    const ids = await idsByTitle(title);
    expect(ids, `seed document "${title}" must be listed for ${allowed}`).not.toHaveLength(0);
    for (const id of ids) {
      expect((await request.get(`${api}/documents/${id}`)).status()).toBe(200);
      const bytes = await request.get(`${api}/documents/${id}/content`, {
        headers: { Range: 'bytes=0-4' },
      });
      expect(bytes.status(), `${allowed} reads "${title}"`).toBe(206);
      expect((await bytes.body()).toString()).toBe('%PDF-');
    }

    await select(denied);
    const visible = await idsByTitle(title);
    expect(visible, `ISOLATION: ${denied} must not list "${title}"`).toHaveLength(0);
    for (const id of ids) {
      for (const suffix of ['', '/content']) {
        await expectError(
          await request.get(`${api}/documents/${id}${suffix}`),
          404,
          'DOCUMENT_NOT_FOUND',
          `ISOLATION: ${denied} must not open "${title}"${suffix}`,
        );
      }
    }
  }

  // Leave the session as it was found.
  if (identity.active_department) await select(identity.active_department.slug);
}

export async function checkRefusedRequests(
  page: Page,
  baseUrl: string,
  anonymous: APIRequestContext,
): Promise<void> {
  const api = `${baseUrl}/api/v1`;
  const origin = new URL(baseUrl).origin;
  const me = await page.request.get(`${api}/auth/me`);
  expect(me.status()).toBe(200);
  const identity = (await me.json()) as {
    csrf_token: string;
    active_department: { id: string; slug: string } | null;
  };
  expect(identity.active_department, 'an active department is selected').not.toBeNull();
  const active = identity.active_department!;
  const { departments } = (await (await page.request.get(`${api}/departments`)).json()) as {
    departments: { id: string; slug: string }[];
  };
  // A real other department: if a refusal were missing, the switch would succeed and be seen.
  const other = departments.find((d) => d.id !== active.id)!;
  const documents = await page.request.get(`${api}/documents`, { params: { limit: 1 } });
  const { items } = (await documents.json()) as { items: { id: string }[] };
  expect(items, 'the active department has at least one document').toHaveLength(1);
  const id = items[0]!.id;

  // No session at all.
  for (const path of [
    '/auth/me',
    '/departments',
    '/documents',
    `/documents/${id}`,
    `/documents/${id}/content`,
    '/conversations',
    '/admin/ping',
  ]) {
    await expectError(
      await anonymous.get(`${api}${path}`),
      401,
      'UNAUTHENTICATED',
      `anonymous GET ${path}`,
    );
  }
  await expectError(
    await anonymous.put(`${api}/session/department`, {
      headers: { Origin: origin },
      data: { department_id: other.id },
    }),
    401,
    'UNAUTHENTICATED',
    'anonymous department switch',
  );

  // A Demo session is not an Admin.
  await expectError(
    await page.request.get(`${api}/admin/ping`),
    403,
    'FORBIDDEN',
    'Demo on an Admin route',
  );

  // A valid session cookie without the CSRF token, with a wrong one, or from a foreign origin.
  const refused: { what: string; code: string; headers: Record<string, string> }[] = [
    { what: 'no CSRF token', code: 'CSRF_INVALID', headers: { Origin: origin } },
    {
      what: 'wrong CSRF token',
      code: 'CSRF_INVALID',
      headers: { Origin: origin, 'X-CSRF-Token': 'not-the-session-token' },
    },
    {
      what: 'foreign origin',
      code: 'ORIGIN_INVALID',
      headers: { Origin: 'https://attacker.invalid', 'X-CSRF-Token': identity.csrf_token },
    },
  ];
  for (const { what, code, headers } of refused) {
    await expectError(
      await page.request.put(`${api}/session/department`, {
        headers,
        data: { department_id: other.id },
      }),
      403,
      code,
      what,
    );
  }
  const after = (await (await page.request.get(`${api}/auth/me`)).json()) as {
    active_department: { id: string } | null;
  };
  expect(after.active_department?.id, 'refused requests changed nothing').toBe(active.id);
}
