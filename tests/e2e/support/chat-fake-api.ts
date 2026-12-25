// A contract-faithful fake of the chat, conversation, status and AI-setting API
// (docs/contracts/chat-api.md) for the mocked Playwright specs. It is NOT backend evidence: the real
// stream is checked in the lead's local trial and in M4-AC20.
//
// Plain routes are answered with page.route on /api/v1/**. The stream is different: route.fulfill can
// only send a finished body, and Stop needs a stream that stays open. So an init script wraps
// window.fetch for POST /api/v1/chat/stream and returns a real ReadableStream that the test drives
// with push/end (the browser's own fetch and ReadableStream code still read it).
import type { Page, Route } from "@playwright/test";

const FIN = {
  id: "00000000-0000-4000-8000-000000000002",
  slug: "finance",
  name: "Finance",
};
const ENG = {
  id: "00000000-0000-4000-8000-000000000003",
  slug: "engineering",
  name: "Engineering",
};

export const CSRF = "csrf-chat-e2e";
export const CONV_ID = "00000000-0000-4000-8000-0000000000c1";
export const MSG_ID = "00000000-0000-4000-8000-0000000000d1";
export const DOC_ID = "00000000-0000-4000-8000-0000000000a1";

export type AiState = "disabled" | "admin_only" | "enabled";
export type AiMode = "pipeline" | "conversational_admins" | "conversational_all";

export interface ChatFakeOptions {
  kind?: "registered" | "admin";
  /** The `reason` of GET /v1/chat/status; anything but `ok` means unavailable. */
  statusReason?: string;
  aiState?: AiState;
  overrideActive?: boolean;
  /** The chat mode (M6); the status follows it with `effective_chat_mode`'s rule. */
  aiMode?: AiMode;
  /** `allowance_percent_left` reported to a conversational caller (M6-AC12). */
  allowancePercent?: number;
  conversations?: { id: string; title: string }[];
  /** Saved messages for CONV_ID. */
  history?: unknown[];
}

export class ChatFakeApi {
  readonly calls: string[] = [];
  aiState: AiState;
  aiMode: AiMode;
  modeUpdatedAt: string | null = null;
  allowancePercent: number;
  statusReason: string;
  conversations: { id: string; title: string }[];
  readonly putBodies: unknown[] = [];

  constructor(private readonly options: ChatFakeOptions = {}) {
    this.aiState = options.aiState ?? "disabled";
    this.aiMode = options.aiMode ?? "pipeline";
    this.allowancePercent = options.allowancePercent ?? 80;
    this.statusReason = options.statusReason ?? "ok";
    this.conversations = options.conversations ?? [];
  }

  async install(page: Page): Promise<void> {
    await page.addInitScript(streamInitScript);
    await page.route("**/api/v1/**", (route) => this.handle(route));
  }

  /** Send raw SSE text as the next chunk of the open chat stream. */
  async push(page: Page, chunk: string) {
    await page.waitForFunction(() => window.__chatStream !== undefined);
    await page.evaluate((text) => window.__chatStream?.push(text), chunk);
  }

  /** Close the stream; harmless when the client already cancelled it after a terminal event. */
  async end(page: Page) {
    await page.waitForFunction(() => window.__chatStream !== undefined);
    await page.evaluate(() => window.__chatStream?.end());
  }

  private json(route: Route, status: number, body: unknown) {
    return route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  }

  private error(route: Route, status: number, code: string) {
    return this.json(route, status, {
      error: { code, message: code, request_id: "req_e2echat" },
    });
  }

  private setting() {
    return {
      state: this.aiState,
      emergency_override_active: this.options.overrideActive ?? false,
      updated_at: "2026-11-20T09:00:00Z",
      mode: this.aiMode,
      mode_updated_at: this.modeUpdatedAt,
    };
  }

  /** Which design answers this caller (docs/contracts/chat-api.md, "The chat mode"). */
  private effectiveMode(admin: boolean): "pipeline" | "conversational" {
    if (this.aiMode === "conversational_all") return "conversational";
    if (this.aiMode === "conversational_admins" && admin) return "conversational";
    return "pipeline";
  }

  private async handle(route: Route): Promise<void> {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api/, "");
    const key = `${request.method()} ${path}`;
    this.calls.push(key);
    const admin = this.options.kind === "admin";

    if (
      request.method() !== "GET" &&
      request.headers()["x-csrf-token"] !== CSRF
    ) {
      return this.error(route, 403, "CSRF_INVALID");
    }
    if (key === "GET /v1/auth/me") {
      return this.json(route, 200, {
        user_id: "44444444-4444-4444-8444-444444444444",
        kind: admin ? "admin" : "registered",
        sign_in_provider: "password",
        email: "user@example.test",
        display_name: null,
        active_department: FIN,
        csrf_token: CSRF,
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
      });
    }
    if (key === "GET /v1/departments") {
      return this.json(route, 200, { departments: [FIN, ENG] });
    }
    if (key === "GET /v1/chat/status") {
      const available = this.statusReason === "ok";
      const conversational = this.effectiveMode(admin) === "conversational";
      return this.json(route, 200, {
        available,
        reason: this.statusReason,
        remaining_today: available ? 19 : 0,
        limit: 20,
        mode: conversational ? "conversational" : "pipeline",
        allowance_percent_left: conversational ? this.allowancePercent : null,
        messages_left: conversational ? 190 : null,
      });
    }
    if (key === "GET /v1/conversations") {
      return this.json(route, 200, {
        items: this.conversations.map((c) => ({
          ...c,
          created_at: "2026-11-20T09:00:00Z",
          updated_at: "2026-11-20T09:00:00Z",
        })),
        has_more: false,
        next_cursor: null,
      });
    }
    if (key === `GET /v1/conversations/${CONV_ID}`) {
      return this.json(route, 200, {
        id: CONV_ID,
        title: "Leave policy",
        created_at: "2026-11-20T09:00:00Z",
        updated_at: "2026-11-20T09:00:00Z",
        messages: this.options.history ?? [],
      });
    }
    if (key === "GET /v1/admin/ai-chat") {
      if (!admin) return this.error(route, 403, "FORBIDDEN");
      return this.json(route, 200, this.setting());
    }
    if (key === "PUT /v1/admin/ai-chat") {
      if (!admin) return this.error(route, 403, "FORBIDDEN");
      // `state`, `mode` or both; each one given is set on its own (422 when neither is).
      const body = request.postDataJSON() as { state?: AiState; mode?: AiMode };
      if (body.state === undefined && body.mode === undefined) {
        return this.error(route, 422, "VALIDATION_ERROR");
      }
      this.putBodies.push(body);
      if (body.state !== undefined) this.aiState = body.state;
      if (body.mode !== undefined) {
        this.aiMode = body.mode;
        this.modeUpdatedAt = "2026-12-17T08:00:00Z";
      }
      return this.json(route, 200, this.setting());
    }
    if (key === "GET /v1/admin/documents") {
      if (!admin) return this.error(route, 403, "FORBIDDEN");
      return this.json(route, 200, {
        items: [],
        has_more: false,
        next_cursor: null,
      });
    }
    return this.error(route, 404, "NOT_FOUND");
  }
}

declare global {
  interface Window {
    __chatStream?: { push(text: string): void; end(): void };
    __chatStreamCancelled?: boolean;
    __chatStreamRequest?: {
      csrf: string | null;
      body: string;
      accept: string | null;
    };
  }
}

/** Runs in the page before any script. Serialised by Playwright, so it must not use outer variables. */
function streamInitScript() {
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    // Read the method and URL without using up the body of the request that goes on to the real fetch.
    const url = new URL(
      input instanceof Request ? input.url : String(input),
      window.location.href,
    );
    const method = (
      init?.method ?? (input instanceof Request ? input.method : "GET")
    ).toUpperCase();
    if (method === "POST" && url.pathname.endsWith("/v1/chat/stream")) {
      const request =
        input instanceof Request ? input.clone() : new Request(input, init);
      window.__chatStreamRequest = {
        csrf: request.headers.get("x-csrf-token"),
        accept: request.headers.get("accept"),
        body: await request.text(),
      };
      window.__chatStreamCancelled = false;
      window.__chatStream = undefined;
      const encoder = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          window.__chatStream = {
            push: (text) => {
              try {
                controller.enqueue(encoder.encode(text));
              } catch {
                // The reader cancelled the stream (a terminal event or Stop).
              }
            },
            end: () => {
              try {
                controller.close();
              } catch {
                // Already cancelled or closed.
              }
            },
          };
        },
        cancel() {
          window.__chatStreamCancelled = true;
        },
      });
      return new Response(body, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    }
    return realFetch(input as RequestInfo, init);
  };
}

export async function installChatApi(
  page: Page,
  options: ChatFakeOptions = {},
): Promise<ChatFakeApi> {
  const api = new ChatFakeApi(options);
  await api.install(page);
  return api;
}

export const sse = (event: string, data: unknown) =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
