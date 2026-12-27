// Minimal Pyodide Web Worker stub for epubslim (full RPC loader implemented in S4-02).

self.addEventListener("message", (event) => {
  const { id, type } = event.data ?? {};
  if (type === "ping") {
    self.postMessage({ id, ok: true, package: "epubslim" });
    return;
  }
  self.postMessage({
    id,
    ok: false,
    error: "Pyodide worker RPC endpoints are scheduled for S4-02.",
  });
});
