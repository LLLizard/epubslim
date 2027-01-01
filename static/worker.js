// Pyodide Web Worker for epubslim (100% client-side, zero uploads).
// Loads pinned Pyodide (Python 3.12), lxml, pillow, more-itertools, vendored cssutils,
// materializes dist/py/epubslim/ into /app using pyodide.FS.mkdirTree, and exposes JSON RPC.

const PYODIDE_VERSION = "0.27.7";
const PYODIDE_CDN = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const VENDORED_CSSUTILS_WHEEL = "./wheels/cssutils-2.11.1-py3-none-any.whl";
const PY_MANIFEST_PATH = "../py/manifest.json";
const PY_ROOT_PREFIX = "../py/";
const APP_FS_ROOT = "/app";
const WORK_FS_ROOT = "/work";

let pyodide = null;
let initPromise = null;
let rpcBridge = null;

function sanitizeTaskId(rawId) {
  const cleaned = String(rawId || "task").replace(/[^A-Za-z0-9_-]/g, "_");
  return cleaned.slice(0, 64) || "task";
}

function removeTreeSafe(targetPath) {
  if (!pyodide) {
    return;
  }
  const fs = pyodide.FS;
  try {
    const stat = fs.stat(targetPath);
    if (fs.isDir(stat.mode)) {
      const entries = fs.readdir(targetPath);
      for (const entry of entries) {
        if (entry === "." || entry === "..") {
          continue;
        }
        removeTreeSafe(`${targetPath}/${entry}`);
      }
      fs.rmdir(targetPath);
    } else {
      fs.unlink(targetPath);
    }
  } catch {
    // Path already absent or cleaned up.
  }
}

async function fetchManifestAndMountPackage(py) {
  const manifestUrl = new URL(PY_MANIFEST_PATH, self.location.href).href;
  const manifestResp = await fetch(manifestUrl, { cache: "no-cache" });
  if (!manifestResp.ok) {
    throw new Error(`Failed to fetch Python manifest (${manifestResp.status}): ${manifestUrl}`);
  }
  const entries = await manifestResp.json();
  if (!Array.isArray(entries) || entries.length === 0) {
    throw new Error("Python manifest.json is empty or malformed.");
  }

  py.FS.mkdirTree(APP_FS_ROOT);
  py.FS.mkdirTree(WORK_FS_ROOT);

  const fetched = await Promise.all(
    entries.map(async (relPath) => {
      if (typeof relPath !== "string" || relPath.includes("..") || relPath.startsWith("/")) {
        throw new Error(`Unsafe module path in manifest: ${String(relPath)}`);
      }
      const fileUrl = new URL(`${PY_ROOT_PREFIX}${relPath}`, self.location.href).href;
      const resp = await fetch(fileUrl, { cache: "no-cache" });
      if (!resp.ok) {
        throw new Error(`Failed to fetch module ${relPath} (${resp.status})`);
      }
      const data = new Uint8Array(await resp.arrayBuffer());
      return { relPath, data };
    })
  );

  for (const { relPath, data } of fetched) {
    const fullPath = `${APP_FS_ROOT}/${relPath}`;
    const lastSlash = fullPath.lastIndexOf("/");
    const parentDir = fullPath.slice(0, lastSlash);
    py.FS.mkdirTree(parentDir);
    py.FS.writeFile(fullPath, data);
  }
}

async function initializeRuntime() {
  if (pyodide && rpcBridge) {
    return JSON.parse(rpcBridge.init_payload());
  }
  if (initPromise) {
    return initPromise;
  }

  initPromise = (async () => {
    self.postMessage({ type: "boot_status", phase: "pyodide" });
    self.importScripts(`${PYODIDE_CDN}pyodide.js`);

    const py = await self.loadPyodide({ indexURL: PYODIDE_CDN });
    pyodide = py;

    self.postMessage({ type: "boot_status", phase: "packages" });
    await py.loadPackage(["lxml", "pillow", "more-itertools", "micropip"]);

    const wheelUrl = new URL(VENDORED_CSSUTILS_WHEEL, self.location.href).href;
    const micropip = py.pyimport("micropip");
    try {
      const install = micropip.install;
      try {
        await install.callKwargs([wheelUrl], { deps: false });
      } finally {
        install.destroy();
      }
    } finally {
      micropip.destroy();
    }

    self.postMessage({ type: "boot_status", phase: "modules" });
    await fetchManifestAndMountPackage(py);

    py.globals.set("_js_emit_progress", (bookId, eventJson) => {
      try {
        self.postMessage({
          type: "progress",
          bookId: String(bookId),
          event: JSON.parse(String(eventJson)),
        });
      } catch {
        // Ignore malformed progress event serialization.
      }
    });

    await py.runPythonAsync(`
import json
import sys
from pathlib import Path

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import epubslim.web.api as _api


class _EpubslimRpcBridge:
    def init_payload(self) -> str:
        return json.dumps({
            "profiles": _api.list_profiles(),
            "maxFileSize": _api.MAX_FILE_SIZE,
        })

    def inspect(self, path: str, filename: str, file_size: int) -> str:
        return json.dumps(_api.inspect_upload(path, filename, int(file_size)))

    def validate(self, params_json: str) -> str:
        params = json.loads(params_json)
        return json.dumps(_api.validate_options(params))

    def process(
        self,
        book_id: str,
        input_path: str,
        output_path: str,
        filename: str,
        params_json: str,
    ) -> str:
        params = json.loads(params_json)

        def _on_progress(event: dict) -> None:
            _js_emit_progress(book_id, json.dumps(event))

        report = _api.run_process(
            input_path=input_path,
            output_path=output_path,
            filename=filename,
            params=params,
            progress_callback=_on_progress,
        )
        return json.dumps(report)

    def build_zip(self, entries_json: str, zip_path: str) -> str:
        raw_entries = json.loads(entries_json)
        entries = [(str(item[0]), str(item[1])) for item in raw_entries]
        _api.build_zip(entries, zip_path)
        return json.dumps({"ok": True})


_epubslim_rpc = _EpubslimRpcBridge()
`);

    rpcBridge = py.globals.get("_epubslim_rpc");
    const initData = JSON.parse(rpcBridge.init_payload());
    return {
      ...initData,
      pyodideVersion: PYODIDE_VERSION,
    };
  })().catch((err) => {
    initPromise = null;
    throw err;
  });

  return initPromise;
}

async function handleInspect(payload) {
  await initializeRuntime();
  const taskId = sanitizeTaskId(payload.bookId);
  const filename = String(payload.filename || "book.epub");
  const bytes = payload.bytes instanceof Uint8Array ? payload.bytes : new Uint8Array(payload.bytes);
  const taskDir = `${WORK_FS_ROOT}/inspect_${taskId}`;
  const inputPath = `${taskDir}/input.epub`;

  pyodide.FS.mkdirTree(taskDir);
  try {
    pyodide.FS.writeFile(inputPath, bytes);
    const resultJson = rpcBridge.inspect(inputPath, filename, bytes.byteLength);
    return JSON.parse(resultJson);
  } finally {
    removeTreeSafe(taskDir);
  }
}

async function handleValidate(payload) {
  await initializeRuntime();
  const paramsJson = JSON.stringify(payload.params ?? {});
  const resultJson = rpcBridge.validate(paramsJson);
  return JSON.parse(resultJson);
}

async function handleProcess(payload) {
  await initializeRuntime();
  const bookId = String(payload.bookId || "book");
  const taskId = sanitizeTaskId(bookId);
  const filename = String(payload.filename || "book.epub");
  const bytes = payload.bytes instanceof Uint8Array ? payload.bytes : new Uint8Array(payload.bytes);
  const paramsJson = JSON.stringify(payload.params ?? {});

  const taskDir = `${WORK_FS_ROOT}/proc_${taskId}`;
  const inputPath = `${taskDir}/input.epub`;
  const outputPath = `${taskDir}/output.epub`;

  pyodide.FS.mkdirTree(taskDir);
  try {
    pyodide.FS.writeFile(inputPath, bytes);
    const reportJson = rpcBridge.process(bookId, inputPath, outputPath, filename, paramsJson);
    const report = JSON.parse(reportJson);

    let outputBytes = null;
    if (report.success) {
      const raw = pyodide.FS.readFile(outputPath);
      outputBytes = new Uint8Array(raw.byteLength);
      outputBytes.set(raw);
    }
    return { report, outputBytes };
  } finally {
    removeTreeSafe(taskDir);
  }
}

async function handleBuildZip(payload) {
  await initializeRuntime();
  const items = Array.isArray(payload.items) ? payload.items : [];
  if (items.length === 0) {
    throw new Error("No optimized EPUB files available to package.");
  }

  const batchDir = `${WORK_FS_ROOT}/zip_${Date.now()}_${Math.floor(Math.random() * 1e6)}`;
  const zipPath = `${batchDir}/epubslim-optimized.zip`;
  pyodide.FS.mkdirTree(batchDir);

  try {
    const entries = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      const itemBytes =
        item.bytes instanceof Uint8Array ? item.bytes : new Uint8Array(item.bytes);
      const stagedPath = `${batchDir}/item_${i}.epub`;
      pyodide.FS.writeFile(stagedPath, itemBytes);
      entries.push([stagedPath, String(item.filename || `book_${i + 1}.epub`)]);
    }

    rpcBridge.build_zip(JSON.stringify(entries), zipPath);
    const rawZip = pyodide.FS.readFile(zipPath);
    const zipBytes = new Uint8Array(rawZip.byteLength);
    zipBytes.set(rawZip);
    return { zipBytes };
  } finally {
    removeTreeSafe(batchDir);
  }
}

function handleCleanup(payload) {
  if (!pyodide) {
    return { cleaned: true };
  }
  if (payload && payload.bookId) {
    const taskId = sanitizeTaskId(payload.bookId);
    removeTreeSafe(`${WORK_FS_ROOT}/inspect_${taskId}`);
    removeTreeSafe(`${WORK_FS_ROOT}/proc_${taskId}`);
  } else {
    removeTreeSafe(WORK_FS_ROOT);
    pyodide.FS.mkdirTree(WORK_FS_ROOT);
  }
  return { cleaned: true };
}

self.addEventListener("message", async (event) => {
  const { id, type, payload } = event.data ?? {};
  try {
    if (type === "ping") {
      self.postMessage({ id, ok: true, data: { package: "epubslim" } });
      return;
    }
    if (type === "init") {
      const data = await initializeRuntime();
      self.postMessage({ id, ok: true, data });
      return;
    }
    if (type === "inspect") {
      const data = await handleInspect(payload || {});
      self.postMessage({ id, ok: true, data });
      return;
    }
    if (type === "validate") {
      const data = await handleValidate(payload || {});
      self.postMessage({ id, ok: true, data });
      return;
    }
    if (type === "process") {
      const { report, outputBytes } = await handleProcess(payload || {});
      const transfer = outputBytes ? [outputBytes.buffer] : [];
      self.postMessage({ id, ok: true, data: { report, outputBytes } }, transfer);
      return;
    }
    if (type === "build_zip") {
      const { zipBytes } = await handleBuildZip(payload || {});
      self.postMessage({ id, ok: true, data: { zipBytes } }, [zipBytes.buffer]);
      return;
    }
    if (type === "cleanup") {
      const data = handleCleanup(payload || {});
      self.postMessage({ id, ok: true, data });
      return;
    }
    self.postMessage({ id, ok: false, error: `Unknown worker RPC action: ${String(type)}` });
  } catch (err) {
    self.postMessage({
      id,
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    });
  }
});
