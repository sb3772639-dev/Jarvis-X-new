import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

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
import IntegrationsPage from "./page";

const apiMock = vi.mocked(api);

const httpMcp = {
  id: "m-http",
  name: "remote tools",
  transport: "http",
  endpoint: "https://tools.example.com/mcp",
  command: null,
  allowed_tools: [],
  is_active: false,
  connection_status: "not_checked",
  last_error: null,
  checked_at: null,
  has_token: false,
  discovered_tools: [],
};

const stdioMcp = {
  id: "m-stdio",
  name: "local fixture",
  transport: "stdio",
  endpoint: null,
  command: ["npx", "-y", "my-mcp-server"],
  allowed_tools: ["echo_tool"],
  is_active: true,
  connection_status: "connected",
  last_error: null,
  checked_at: null,
  has_token: false,
  discovered_tools: [
    { name: "echo_tool", description: "Echo", inputSchema: { type: "object" } },
  ],
};

/** Route every path so reloads inside the page keep working. */
function routeApi(mcps: unknown[] = []) {
  apiMock.mockImplementation((async (path: string) => {
    if (path === "/integrations") return { integrations: [] };
    if (path === "/integrations/webhooks") return [];
    if (path === "/integrations/mcp") return mcps;
    return {};
  }) as never);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("integrations page — MCP transports", () => {
  test("lists an http MCP row with its endpoint", async () => {
    routeApi([httpMcp]);
    render(<IntegrationsPage />);
    expect(await screen.findByText("remote tools")).toBeTruthy();
    expect(screen.getByText("https://tools.example.com/mcp")).toBeTruthy();
  });

  test("lists a stdio MCP row as argv, not an endpoint", async () => {
    routeApi([stdioMcp]);
    render(<IntegrationsPage />);
    expect(await screen.findByText("local fixture")).toBeTruthy();
    expect(
      screen.getByText("stdio: npx -y my-mcp-server"),
    ).toBeTruthy();
    expect(screen.queryByText(/https:\/\//)).toBeNull();
  });

  test("register stdio server sends parsed argv (JSON form → array)", async () => {
    routeApi([]);
    render(<IntegrationsPage />);
    await screen.findByText("Register inactive server");

    fireEvent.change(screen.getByLabelText("Transport"), {
      target: { value: "stdio" },
    });
    fireEvent.change(screen.getByLabelText(/server name/i), {
      target: { value: "local tools" },
    });
    fireEvent.change(screen.getByLabelText(/command/i), {
      target: { value: '["npx", "-y", "server"]' },
    });
    fireEvent.click(screen.getByRole("button", { name: /register inactive server/i }));

    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/integrations/mcp",
        expect.objectContaining({
          method: "POST",
          json: expect.objectContaining({
            name: "local tools",
            transport: "stdio",
            command: ["npx", "-y", "server"],
          }),
        }),
      ),
    );
  });

  test("stdio with invalid JSON argv shows honest error, no request", async () => {
    routeApi([]);
    render(<IntegrationsPage />);
    await screen.findByText("Register inactive server");

    fireEvent.change(screen.getByLabelText("Transport"), {
      target: { value: "stdio" },
    });
    fireEvent.change(screen.getByLabelText(/server name/i), {
      target: { value: "broken" },
    });
    fireEvent.change(screen.getByLabelText(/command/i), {
      target: { value: "npx -y server" }, // shell string, not JSON argv
    });
    fireEvent.click(screen.getByRole("button", { name: /register inactive server/i }));

    expect(
      await screen.findByText(/must be valid JSON argv/i),
    ).toBeTruthy();
    expect(apiMock).toHaveBeenCalledTimes(3); // initial load only (Promise.all)
  });

  test("register http server still sends the endpoint", async () => {
    routeApi([]);
    render(<IntegrationsPage />);
    await screen.findByText("Register inactive server");

    fireEvent.change(screen.getByLabelText(/server name/i), {
      target: { value: "remote tools" },
    });
    fireEvent.change(screen.getByLabelText(/endpoint/i), {
      target: { value: "https://tools.example.com/mcp" },
    });
    fireEvent.click(screen.getByRole("button", { name: /register inactive server/i }));

    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/integrations/mcp",
        expect.objectContaining({
          method: "POST",
          json: expect.objectContaining({
            transport: "http",
            endpoint: "https://tools.example.com/mcp",
          }),
        }),
      ),
    );
  });
});
