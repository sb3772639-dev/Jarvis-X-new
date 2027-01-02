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
import WorkflowsPage from "./page";

const apiMock = vi.mocked(api);

const workflow = {
  id: "w1",
  name: "Daily report",
  description: null,
  trigger_type: "schedule",
  trigger_config: { daily_at: "09:00" },
  definition: { goal: "show company overview" },
  is_active: true,
  run_count: 3,
  last_run_at: "2026-12-30T09:00:00Z",
  last_status: "completed",
  created_at: null,
};

const queuePayload = {
  counts: { pending: 1, running: 0, done: 12, dead: 1 },
  jobs: [
    {
      id: "j1",
      kind: "workflow.run",
      status: "dead",
      attempts: 3,
      max_attempts: 3,
      run_at: null,
      last_error: "handler exploded",
      created_at: null,
    },
    {
      id: "j2",
      kind: "workflow.run",
      status: "done",
      attempts: 1,
      max_attempts: 3,
      run_at: null,
      last_error: null,
      created_at: null,
    },
  ],
};

function routeApi() {
  apiMock.mockImplementation((async (path: string) => {
    if (path === "/work/workflows") return [workflow];
    if (path === "/work/job-queue") return queuePayload;
    return {};
  }) as never);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("workflows page — durable job queue visibility", () => {
  test("lists workflows as before", async () => {
    routeApi();
    render(<WorkflowsPage />);
    expect(await screen.findByText("Daily report")).toBeTruthy();
    expect(screen.getByText(/3 runs/)).toBeTruthy();
  });

  test("queue card shows honest counts", async () => {
    routeApi();
    render(<WorkflowsPage />);
    expect(await screen.findByText("Durable job queue")).toBeTruthy();
    expect(screen.getByText("pending:")).toBeTruthy();
    expect(screen.getByText("dead:")).toBeTruthy();
    expect(screen.getByText("12")).toBeTruthy(); // done count rendered
  });

  test("dead jobs surface their last_error (nothing hidden)", async () => {
    routeApi();
    render(<WorkflowsPage />);
    expect(await screen.findByText(/handler exploded/)).toBeTruthy();
    expect(screen.getByText(/attempts 3\/3/)).toBeTruthy();
    // the done job's null error is not displayed as a failure
    expect(screen.queryByText(/no error recorded/)).toBeNull();
  });

  test("queue failure never breaks the workflows list", async () => {
    apiMock.mockImplementation((async (path: string) => {
      if (path === "/work/workflows") return [workflow];
      if (path === "/work/job-queue") throw new Error("queue down");
      return {};
    }) as never);
    render(<WorkflowsPage />);
    expect(await screen.findByText("Daily report")).toBeTruthy();
    expect(screen.queryByText("Durable job queue")).toBeNull();
  });
});
