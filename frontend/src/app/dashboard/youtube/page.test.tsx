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
import YouTubePage from "./page";

const apiMock = vi.mocked(api);

const readyJob = {
  id: "v1",
  topic: "AI market 2027",
  language: "en",
  status: "ready",
  stage: "Ready",
  progress: 100,
  title: "AI market 2027",
  youtube_id: null,
  youtube_url: null,
  error: null,
  has_video: true,
  created_at: "2027-01-01T10:00:00Z",
};

const uploadedJob = {
  ...readyJob,
  id: "v2",
  topic: "Old video",
  title: "Old video",
  youtube_id: "yt123",
  youtube_url: "https://youtube.com/watch?v=yt123",
};

function routeApi(status: Record<string, unknown>) {
  apiMock.mockImplementation((async (path: string) => {
    if (path === "/video/jobs") return [readyJob, uploadedJob];
    if (path === "/video/youtube/status") return status;
    if (path === "/video/jobs/v1/youtube") {
      return { youtube_url: "https://youtube.com/watch?v=new1" };
    }
    return {};
  }) as never);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("youtube page — channel + upload queue", () => {
  test("shows honest not-connected status with setup hint", async () => {
    routeApi({
      configured: false,
      connected: false,
      hint: "Set GOOGLE_CLIENT_ID/SECRET in backend/.env",
    });
    render(<YouTubePage />);
    expect(await screen.findByText("Not configured")).toBeTruthy();
    expect(
      screen.getByText("Set GOOGLE_CLIENT_ID/SECRET in backend/.env"),
    ).toBeTruthy();
    expect(screen.getByText("Connect YouTube")).toBeTruthy();
  });

  test("shows connected account without a connect button", async () => {
    routeApi({ configured: true, connected: true, account: "channel@x.com" });
    render(<YouTubePage />);
    expect(await screen.findByText("Connected")).toBeTruthy();
    expect(screen.getByText("channel@x.com")).toBeTruthy();
    expect(screen.queryByText("Connect YouTube")).toBeNull();
  });

  test("upload button appears only for ready+has_video jobs and POSTs", async () => {
    routeApi({ configured: true, connected: true });
    render(<YouTubePage />);
    // already-uploaded job shows a Watch link instead of Upload
    expect(await screen.findByText("Watch ↗")).toBeTruthy();
    const upload = screen.getByText("↑ Upload");
    fireEvent.click(upload);
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/video/jobs/v1/youtube", {
        method: "POST",
      }),
    );
    // success is only announced with the real returned URL (no fake links)
    expect(
      await screen.findByText(/YouTube pe upload ho gaya/),
    ).toBeTruthy();
    // both jobs now show Watch links (uploaded ones only)
    expect(screen.getAllByText("Watch ↗").length).toBeGreaterThanOrEqual(2);
  });

  test("page links to Video Automation for creating videos", async () => {
    routeApi({ configured: false, connected: false });
    render(<YouTubePage />);
    const link = await screen.findByText("+ New video");
    expect(link.getAttribute("href")).toBe("/dashboard/video");
  });
});
