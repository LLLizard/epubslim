// Minimal epubslim Web UI entry stub (full UI implemented in S4-02).

const statusEl = document.getElementById("status-text");

if (statusEl) {
  statusEl.textContent = "epubslim static shell loaded. Full Pyodide UI will be wired in S4-02.";
}
