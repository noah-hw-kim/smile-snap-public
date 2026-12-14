import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, apiFetch, registerUnauthorizedHandler } from "./client";

describe("apiFetch", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    registerUnauthorizedHandler(null);
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("injects Authorization Bearer header from localStorage", async () => {
    localStorage.setItem("authToken", "test-jwt-token");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    globalThis.fetch = fetchMock;

    const result = await apiFetch<{ ok: boolean }>("/users/123");

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0]!;
    const headers = new Headers((init as RequestInit).headers);
    expect(headers.get("Authorization")).toBe("Bearer test-jwt-token");
  });

  it("returns undefined on 204 No Content without parsing JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    globalThis.fetch = fetchMock;

    const result = await apiFetch<void>("/screenshots/p1", { method: "DELETE" });
    expect(result).toBeUndefined();
  });

  it("throws ApiError with fallback status message on non-JSON error responses", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("<html>502 Bad Gateway</html>", { status: 502 })
    );
    globalThis.fetch = fetchMock;

    await expect(apiFetch("/users/123")).rejects.toMatchObject({
      name: "ApiError",
      status: 502,
      message: "HTTP error! status: 502",
    });
  });

  it("invokes unauthorized handler on 401 unless skipped", async () => {
    const onUnauthorized = vi.fn();
    registerUnauthorizedHandler(onUnauthorized);
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ detail: "Token expired" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        })
      )
    );
    globalThis.fetch = fetchMock;

    await expect(apiFetch("/users/123")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);

    await expect(
      apiFetch("/token", { method: "POST", skipUnauthorizedHandler: true })
    ).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });
});

describe("api.waitForGenerationJob", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  const jobResponse = (status: string) =>
    new Response(JSON.stringify({ jobId: "job-1", status, entry: null }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });

  it("polls the job status endpoint until the job is no longer pending", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(jobResponse("pending")).mockResolvedValueOnce(jobResponse("ready"));
    globalThis.fetch = fetchMock;

    const job = await api.waitForGenerationJob({ jobId: "job-1", status: "pending", entry: null }, 0);

    expect(job.status).toBe("ready");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(String(fetchMock.mock.calls[0]![0])).toContain("/screenshots/jobs/job-1");
  });

  it("does not poll when the job is already finished (inline generation)", async () => {
    const fetchMock = vi.fn();
    globalThis.fetch = fetchMock;

    const job = await api.waitForGenerationJob({ jobId: "job-1", status: "ready", entry: null }, 0);

    expect(job.status).toBe("ready");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns the still-pending job once the timeout passes", async () => {
    globalThis.fetch = vi.fn().mockImplementation(() => Promise.resolve(jobResponse("pending")));

    const job = await api.waitForGenerationJob({ jobId: "job-1", status: "pending", entry: null }, 0, 5);

    expect(job.status).toBe("pending");
  });
});
