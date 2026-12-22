import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { DataTable, type Column } from "../DataTable";

// Mock the API layer — component must never hit a real network.
vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    status: number;
    detail: string;
    constructor(status: number, body: Record<string, unknown>) {
      super(String(body.detail ?? "Request failed"));
      this.status = status;
      this.detail = this.message;
    }
  }
  return {
    ApiError,
    api: vi.fn(),
  };
});

import { api, ApiError } from "@/lib/api";

type Row = { id: string; name: string; status: string };

const columns: Column<Row>[] = [
  { key: "name", header: "NAME", render: (r) => r.name },
  { key: "status", header: "STATUS", render: (r) => r.status },
];

const apiMock = vi.mocked(api);

beforeEach(() => {
  vi.clearAllMocks();
});

function renderTable(props: Partial<Parameters<typeof DataTable<Row>>[0]> = {}) {
  return render(
    <DataTable<Row>
      title="Leads"
      endpoint="/crm/leads"
      columns={columns}
      searchField="name"
      statusField="status"
      statuses={["new", "won"]}
      {...props}
    />
  );
}

describe("DataTable", () => {
  test("renders rows from array response", async () => {
    apiMock.mockResolvedValue([
      { id: "1", name: "Acme", status: "new" },
      { id: "2", name: "Globex", status: "won" },
    ]);
    renderTable();
    expect(screen.getByText(/Loading/)).toBeDefined();
    await waitFor(() => expect(screen.getByText("Acme")).toBeDefined());
    expect(screen.getByText("Globex")).toBeDefined();
    expect(screen.getByText("2 records")).toBeDefined();
  });

  test("renders rows from { items } response shape", async () => {
    apiMock.mockResolvedValue({ items: [{ id: "1", name: "Initech", status: "new" }] });
    renderTable();
    await waitFor(() => expect(screen.getByText("Initech")).toBeDefined());
    expect(screen.getByText("1 record")).toBeDefined();
  });

  test("shows error alert when API fails with ApiError (message shown)", async () => {
    apiMock.mockRejectedValue(new ApiError(503, { detail: "boom-network" }));
    renderTable();
    await waitFor(() => expect(screen.getByRole("alert")).toBeDefined());
    expect(screen.getByRole("alert").textContent).toContain("boom-network");
  });

  test("non-ApiError failure shows generic message (no leak)", async () => {
    apiMock.mockRejectedValue(new Error("internal-stack-trace"));
    renderTable();
    await waitFor(() => expect(screen.getByRole("alert")).toBeDefined());
    expect(screen.getByRole("alert").textContent).toBe("Failed to load");
  });

  test("empty response shows empty state", async () => {
    apiMock.mockResolvedValue([]);
    renderTable();
    await waitFor(() => expect(screen.getByText("Nothing here yet")).toBeDefined());
  });

  test("client-side search filters rows", async () => {
    apiMock.mockResolvedValue([
      { id: "1", name: "Acme", status: "new" },
      { id: "2", name: "Globex", status: "won" },
    ]);
    renderTable();
    await waitFor(() => expect(screen.getByText("Globex")).toBeDefined());
    const search = screen.getByLabelText("Search");
    fireEvent.change(search, { target: { value: "acme" } });
    await waitFor(() => expect(screen.queryByText("Globex")).toBeNull());
    expect(screen.getByText("Acme")).toBeDefined();
  });

  test("status filter narrows rows", async () => {
    apiMock.mockResolvedValue([
      { id: "1", name: "Acme", status: "new" },
      { id: "2", name: "Globex", status: "won" },
    ]);
    renderTable();
    await waitFor(() => expect(screen.getByText("Globex")).toBeDefined());
    const select = screen.getByLabelText("Filter by status");
    fireEvent.change(select, { target: { value: "new" } });
    await waitFor(() => expect(screen.queryByText("Globex")).toBeNull());
    expect(screen.getByText("Acme")).toBeDefined();
  });

  test("create button opens modal with form", async () => {
    apiMock.mockResolvedValue([]);
    renderTable({
      canCreate: true,
      createLabel: "+ New lead",
      createForm: <div>lead-form-fields</div>,
    });
    await waitFor(() => expect(screen.getByText("Nothing here yet")).toBeDefined());
    const btn = screen.getByText("+ New lead");
    btn.click();
    await waitFor(() => expect(screen.getByRole("dialog")).toBeDefined());
    expect(screen.getByText("lead-form-fields")).toBeDefined();
  });
});
