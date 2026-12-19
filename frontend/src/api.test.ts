import { afterEach, describe, expect, it, vi } from "vitest";

/** The launch token must never be JS-readable or ride a URL: it is
 * exchanged once for the server's HttpOnly cookie and then forgotten. */
describe("launch token handling", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
    window.history.replaceState(null, "", "/");
    window.sessionStorage.clear();
  });

  it("exchanges ?token= for the cookie and stores nothing", async () => {
    window.sessionStorage.setItem("cullr_token", "stale-copy");
    window.history.replaceState(null, "", "/?token=launch-secret");
    const fetchMock = vi.fn(async (..._args: unknown[]) =>
      new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const api = await import("./api");
    await api.api.capabilities();

    // Bootstrap: one POST presenting the token in a header.
    const [bootstrapPath, bootstrapInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(bootstrapPath).toBe("/api/session");
    expect(bootstrapInit.method).toBe("POST");
    expect(
      (bootstrapInit.headers as Record<string, string>)["X-Cullr-Token"],
    ).toBe("launch-secret");

    // The real call carries no token at all — the cookie does the work —
    // but does carry the CSRF custom header.
    const [, callInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    const headers = callInit.headers as Record<string, string>;
    expect(headers["X-Cullr-Token"]).toBeUndefined();
    expect(headers["X-Cullr-Request"]).toBe("1");
    expect(callInit.credentials).toBe("same-origin");

    // Nothing JS-readable remains, and the address bar is clean.
    expect(window.sessionStorage.getItem("cullr_token")).toBeNull();
    expect(window.location.search).toBe("");

    // Image URLs never carry the token; <img> sends the cookie itself.
    const photo = { id: 7 } as Parameters<typeof api.thumbUrl>[0];
    expect(api.thumbUrl(photo)).toBe("/api/photos/7/image?size=thumb");
    expect(api.previewUrl(photo)).not.toContain("token");
    expect(api.faceUrl(7, 3)).not.toContain("token");
    expect(api.folderPreviewUrl("/tmp/a b.jpg")).not.toContain("token=");
  });
});
