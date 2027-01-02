import { beforeEach, describe, expect, test, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// Page must never hit a real network — mock API + auth only.
vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {
    status: number;
    constructor(message: string, status = 500) {
      super(message);
      this.status = status;
    }
  },
  api: vi.fn(),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ can: () => true }),
}));

import { api } from "@/lib/api";
import WhatsAppPage from "./page";

const apiMock = vi.mocked(api);

const pendingApproval = {
  id: "a1",
  action: "whatsapp_send",
  target: "+92 300 1234567",
  status: "pending",
  risk_level: "medium",
  requested_by_label: "Owner",
  created_at: "2027-01-01T10:00:00Z",
};

const auditItem = {
  id: "l1",
  action: "whatsapp_send",
  entity: "whatsapp",
  detail: JSON.stringify({ target: "+92 300 1234567", status: "sent" }),
  created_at: "2027-01-01T11:00:00Z",
};

function routeApi(configured: boolean) {
  apiMock.mockImplementation((async (path: string) => {
    if (path === "/outreach/status") {
      return {
        whatsapp: {
          configured,
          status: configured ? "configured" : "not_configured",
          hint: configured
            ? undefined
            : "Set WHATSAPP_ACCESS_TOKEN + WHATSAPP_PHONE_NUMBER_ID in backend/.env",
          provider: "meta_whatsapp_cloud_api",
        },
      };
    }
    if (path.startsWith("/agents/approvals")) return [pendingApproval];
    if (path.startsWith("/security/audit-logs")) return { items: [auditItem] };
    return {};
  }) as never);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("whatsapp page — honest status + approval-gated sends", () => {
  test("shows not_configured with the real setup hint", async () => {
    routeApi(false);
    render(<WhatsAppPage />);
    expect(await screen.findByText("Not configured")).toBeTruthy();
    expect(
      screen.getByText(
        "Set WHATSAPP_ACCESS_TOKEN + WHATSAPP_PHONE_NUMBER_ID in backend/.env",
      ),
    ).toBeTruthy();
    expect(screen.getByText("docs/WHATSAPP.md")).toBeTruthy();
  });

  test("shows ready state when keys are configured", async () => {
    routeApi(true);
    render(<WhatsAppPage />);
    expect(await screen.findByText("Ready")).toBeTruthy();
    expect(screen.queryByText("Not configured")).toBeNull();
  });

  test("lists pending whatsapp approvals (display only)", async () => {
    routeApi(true);
    render(<WhatsAppPage />);
    expect(await screen.findByText("Pending approval-gated sends (1)")).toBeTruthy();
    // same number can legitimately appear in pending + audit trail
    expect(screen.getAllByText("+92 300 1234567").length).toBeGreaterThanOrEqual(1);
    // decide buttons live on the Approvals page, not here
    expect(screen.queryByText("Approve")).toBeNull();
  });

  test("recent activity comes from the audit trail", async () => {
    routeApi(true);
    render(<WhatsAppPage />);
    expect(await screen.findByText("Recent WhatsApp activity (1)")).toBeTruthy();
    expect(screen.getByText(/status: sent/)).toBeTruthy();
  });

  test("safety rules are stated (no send without approval)", async () => {
    routeApi(false);
    render(<WhatsAppPage />);
    expect(
      await screen.findByText(
        "2. Hamesha human approval — Approvals page se approve/reject.",
      ),
    ).toBeTruthy();
    expect(screen.getByText(/fake "sent" kabhi nahi/)).toBeTruthy();
  });
});
