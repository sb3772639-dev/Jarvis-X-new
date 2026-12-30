import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// Page must never hit a real network — mock the API layer only.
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

import { api } from "@/lib/api";
import MemoryPage from "./page";

const apiMock = vi.mocked(api);

const listItem = {
  id: "m1",
  kind: "preference",
  key: "report_day",
  value: "har somvar ko report bhejo",
  importance: 5,
  updated_at: null,
};

const recallPayload = {
  query: "somvar report",
  mode: "keyword",
  note: "Embeddings not configured (GEMINI_API_KEY empty) — keyword recall is used.",
  embedded: "0/1",
  results: [{ ...listItem, score: 1 }],
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("memory page", () => {
  test("loads and lists stored memories", async () => {
    apiMock.mockResolvedValueOnce([listItem]);
    render(<MemoryPage />);
    expect(await screen.findByText("report_day")).toBeTruthy();
    expect(apiMock).toHaveBeenCalledWith("/ai/memory");
    expect(
      screen.getByText(/har somvar ko report bhejo/),
    ).toBeTruthy();
  });

  test("recall search calls the endpoint and shows mode + results", async () => {
    apiMock.mockResolvedValueOnce([listItem]);
    apiMock.mockResolvedValueOnce(recallPayload);
    render(<MemoryPage />);
    await screen.findByText("report_day");

    fireEvent.change(
      screen.getByPlaceholderText(/Jarvis yaad kya rakhta hai/),
      { target: { value: "somvar report" } },
    );
    fireEvent.click(screen.getByRole("button", { name: /search memory/i }));

    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/ai/memory/recall?q=somvar%20report&limit=5",
      ),
    );
    expect(await screen.findByText("keyword")).toBeTruthy();
    expect(screen.getByText(/GEMINI_API_KEY empty/)).toBeTruthy();
    expect(screen.getByText("score 1")).toBeTruthy();
    expect(screen.getByText("embedded 0/1")).toBeTruthy();
  });

  test("empty query never calls recall (button disabled)", async () => {
    apiMock.mockResolvedValueOnce([listItem]);
    render(<MemoryPage />);
    await screen.findByText("report_day");
    expect(
      screen.getByRole("button", { name: /search memory/i }),
    ).toHaveProperty("disabled", true);
    expect(apiMock).toHaveBeenCalledTimes(1); // list only
  });

  test("recall failure shows an honest error, no results", async () => {
    apiMock.mockResolvedValueOnce([listItem]);
    apiMock.mockRejectedValueOnce(new Error("recall exploded"));
    render(<MemoryPage />);
    await screen.findByText("report_day");

    fireEvent.change(
      screen.getByPlaceholderText(/Jarvis yaad kya rakhta hai/),
      { target: { value: "anything" } },
    );
    fireEvent.click(screen.getByRole("button", { name: /search memory/i }));

    expect(await screen.findByText("recall exploded")).toBeTruthy();
    expect(screen.queryByText(/score/)).toBeNull();
  });

  test("no-match recall shows EmptyState, not an error", async () => {
    apiMock.mockResolvedValueOnce([listItem]);
    apiMock.mockResolvedValueOnce({
      ...recallPayload,
      results: [],
    });
    render(<MemoryPage />);
    await screen.findByText("report_day");

    fireEvent.change(
      screen.getByPlaceholderText(/Jarvis yaad kya rakhta hai/),
      { target: { value: "zebra" } },
    );
    fireEvent.click(screen.getByRole("button", { name: /search memory/i }));

    expect(await screen.findByText("Koi match nahi")).toBeTruthy();
    expect(screen.queryByText(/recall exploded/)).toBeNull();
  });
});
