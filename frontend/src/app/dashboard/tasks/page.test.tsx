import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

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
import TasksPage from "./page";

const apiMock = vi.mocked(api);

const task = {
  id: "t1",
  title: "Write report",
  description: null,
  status: "todo",
  priority: "high",
  due_date: null,
  created_at: "2027-01-01T10:00:00Z",
  completed_at: null,
  project_id: "p1",
};

const project = {
  id: "p1",
  name: "Website relaunch",
  status: "active",
  priority: "high",
  description: null,
};

function routeApi() {
  apiMock.mockImplementation((async (path: string) => {
    if (path.startsWith("/work/tasks")) return { items: [task] };
    if (path === "/work/projects") return [project];
    if (path === "/agents/graphs") return [];
    if (path === "/ai/agents") return [];
    return {};
  }) as never);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("confirm", vi.fn(() => true));
});

describe("tasks page — projects CRUD", () => {
  test("lists projects with task counts", async () => {
    routeApi();
    render(<TasksPage />);
    expect(await screen.findByText("Website relaunch")).toBeTruthy();
    // the one task assigned to p1 is counted in its row
    const row = screen.getByText("Website relaunch").closest("tr");
    expect(row?.textContent).toContain("1");
    expect(row?.textContent).toContain("active");
  });

  test("creates a project through POST /work/projects", async () => {
    routeApi();
    render(<TasksPage />);
    fireEvent.click(await screen.findByText("+ New project"));
    fireEvent.change(await screen.findByLabelText("Name"), {
      target: { value: "Mobile app" },
    });
    fireEvent.click(screen.getByText("Create project"));
    expect(apiMock).toHaveBeenCalledWith("/work/projects", {
      method: "POST",
      json: { name: "Mobile app", priority: "medium" },
    });
  });

  test("edits a project name through PATCH", async () => {
    routeApi();
    render(<TasksPage />);
    fireEvent.click(await screen.findByLabelText("Edit Website relaunch"));
    const input = await screen.findByLabelText("Name for Website relaunch");
    fireEvent.change(input, { target: { value: "Website relaunch v2" } });
    fireEvent.click(screen.getByText("Save"));
    expect(apiMock).toHaveBeenCalledWith("/work/projects/p1", {
      method: "PATCH",
      json: { name: "Website relaunch v2", status: "active" },
    });
  });

  test("deletes a project after confirm through DELETE", async () => {
    routeApi();
    render(<TasksPage />);
    fireEvent.click(await screen.findByLabelText("Delete Website relaunch"));
    expect(window.confirm).toHaveBeenCalled();
    expect(apiMock).toHaveBeenCalledWith("/work/projects/p1", {
      method: "DELETE",
    });
  });

  test("tasks list and graphs still render (regression)", async () => {
    routeApi();
    render(<TasksPage />);
    expect(await screen.findByText("Write report")).toBeTruthy();
    expect(await screen.findByText("Agent Task Graphs")).toBeTruthy();
  });
});
