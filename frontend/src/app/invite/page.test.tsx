import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// Page must never hit a real network — mock API, auth and navigation.
const state = vi.hoisted(() => ({
  token: "invite-token-123",
  acceptInvite: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => ({
    get: (k: string) => (k === "token" ? state.token : null),
  }),
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, body: Record<string, unknown>) {
      super(String(body.detail ?? "Request failed"));
      this.status = status;
    }
  },
  api: vi.fn(),
  tokens: { save: vi.fn(), clear: vi.fn(), access: null, refresh: null },
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ acceptInvite: state.acceptInvite }),
}));

vi.mock("@/components/JarvisCore", () => ({ default: () => null }));

import { api } from "@/lib/api";
import InvitePage from "./page";

const apiMock = vi.mocked(api);
const acceptInviteMock = state.acceptInvite;

beforeEach(() => {
  vi.clearAllMocks();
  state.token = "invite-token-123";
});

function fillForm() {
  fireEvent.change(screen.getByLabelText("Full name"), {
    target: { value: "Ada Lovelace" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "Str0ng!Passw0rd" },
  });
  fireEvent.change(screen.getByLabelText("Confirm password"), {
    target: { value: "Str0ng!Passw0rd" },
  });
}

describe("invite accept page", () => {
  test("valid token shows who was invited", async () => {
    apiMock.mockResolvedValueOnce({
      email: "ada@example.com",
      role: "viewer",
      organization: "Acme",
    });
    render(<InvitePage />);
    expect(await screen.findByText("ada@example.com")).toBeTruthy();
    expect(screen.getByText("You were invited as viewer.")).toBeTruthy();
    expect(screen.getByText("Acme · viewer")).toBeTruthy();
    expect(apiMock).toHaveBeenCalledWith(
      "/auth/invite-info?token=invite-token-123",
    );
  });

  test("invalid token fails honestly with a sign-in link", async () => {
    apiMock.mockRejectedValueOnce(new Error("Invitation invalid or expired."));
    render(<InvitePage />);
    expect(
      await screen.findByText("Invitation invalid or expired."),
    ).toBeTruthy();
    expect(screen.getByRole("link", { name: /sign in/i })).toBeTruthy();
    expect(screen.queryByLabelText("Full name")).toBeNull();
  });

  test("missing token never calls the API", async () => {
    state.token = "";
    render(<InvitePage />);
    expect(
      await screen.findByText(/invitation link is incomplete/i),
    ).toBeTruthy();
    expect(apiMock).not.toHaveBeenCalled();
  });

  test("password mismatch is rejected client-side", async () => {
    apiMock.mockResolvedValueOnce({
      email: "ada@example.com",
      role: "viewer",
      organization: null,
    });
    render(<InvitePage />);
    await screen.findByText("ada@example.com");
    fillForm();
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "different" },
    });
    fireEvent.click(screen.getByRole("button", { name: /accept/i }));
    expect(await screen.findByText("Passwords do not match.")).toBeTruthy();
    expect(acceptInviteMock).not.toHaveBeenCalled();
  });

  test("accept sends the invite payload and navigates to dashboard", async () => {
    apiMock.mockResolvedValueOnce({
      email: "ada@example.com",
      role: "viewer",
      organization: "Acme",
    });
    acceptInviteMock.mockResolvedValueOnce(undefined);
    render(<InvitePage />);
    await screen.findByText("ada@example.com");
    fillForm();
    fireEvent.click(screen.getByRole("button", { name: /accept/i }));
    await waitFor(() => expect(acceptInviteMock).toHaveBeenCalledTimes(1));
    expect(acceptInviteMock).toHaveBeenCalledWith({
      invite_token: "invite-token-123",
      password: "Str0ng!Passw0rd",
      full_name: "Ada Lovelace",
    });
    // middleware marker cookie must be set for /dashboard
    await waitFor(() =>
      expect(document.cookie).toContain("jx_auth=1"),
    );
  });
});
