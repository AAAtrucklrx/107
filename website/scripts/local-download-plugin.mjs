import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { open, realpath } from "node:fs/promises";
import path from "node:path";
import { hasSafeLocalDownload, isLoopbackHostname } from "../src/download.js";

const namespace = "/__local-downloads";
const statusRoute = `${namespace}/status`;

function isLoopbackRequest(req) {
  const host = req.headers.host;
  if (typeof host !== "string" || !/^[a-zA-Z0-9.:[\]-]+$/.test(host)) return false;
  let hostname;
  try { hostname = new URL(`http://${host}`).hostname; } catch { return false; }
  const peer = req.socket?.remoteAddress?.replace(/^::ffff:/i, "");
  return isLoopbackHostname(hostname) && peer !== "localhost" && isLoopbackHostname(peer);
}

async function verifiedFile(repositoryRoot, apk) {
  if (!hasSafeLocalDownload(apk) || !Number.isSafeInteger(apk.bytes) || apk.bytes <= 0 || !/^[a-fA-F0-9]{64}$/.test(apk.sha256)) {
    return { available: false, reason: "invalid-manifest" };
  }
  let handle;
  try {
    const root = await realpath(repositoryRoot);
    const filePath = path.join(root, "mobile", "artifacts", apk.fileName);
    if (await realpath(filePath) !== filePath) return { available: false, reason: "invalid-path" };
    handle = await open(filePath, constants.O_RDONLY | constants.O_NOFOLLOW);
    const stat = await handle.stat();
    if (!stat.isFile()) return { available: false, reason: "invalid-path" };
    if (stat.size !== apk.bytes) return { available: false, reason: "integrity-mismatch" };
    // Send this verified buffer, never reopen the path after hashing it.
    const data = await handle.readFile();
    if (data.length !== apk.bytes || createHash("sha256").update(data).digest("hex") !== apk.sha256.toLowerCase()) {
      return { available: false, reason: "integrity-mismatch" };
    }
    return { available: true, reason: "verified", data };
  } catch (error) {
    return { available: false, reason: error.code === "ENOENT" ? "missing" : error.code === "ELOOP" ? "invalid-path" : "unavailable" };
  } finally {
    await handle?.close();
  }
}

function send(req, res, status, body, headers = {}) {
  const bytes = Buffer.isBuffer(body) ? body : Buffer.from(body);
  res.writeHead(status, {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Type": "text/plain; charset=utf-8",
    "Content-Length": bytes.length,
    ...headers,
  });
  res.end(req.method === "HEAD" ? undefined : bytes);
}

export function localDownloadPlugin({ repositoryRoot, manifest }) {
  const apk = structuredClone(manifest?.apk);
  return {
    name: "xiaowa-local-download",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        // Compare the raw pathname: URL normalization must not erase traversal attempts.
        const pathname = (req.url ?? "").split("?")[0];
        if (!pathname.startsWith(namespace)) return next();
        if (!isLoopbackRequest(req)) return send(req, res, 403, "Local downloads require a loopback connection.");
        if (pathname !== statusRoute && pathname !== apk?.localPreview?.route) return send(req, res, 404, "Download not found.");
        if (req.method !== "GET" && req.method !== "HEAD") return send(req, res, 405, "Method not allowed.", { Allow: "GET, HEAD" });
        const result = await verifiedFile(repositoryRoot, apk);
        if (res.destroyed) return;
        if (pathname === statusRoute) {
          return send(req, res, 200, JSON.stringify({ available: result.available, reason: result.reason }), { "Content-Type": "application/json; charset=utf-8" });
        }
        if (!result.available) return send(req, res, result.reason === "integrity-mismatch" ? 409 : 404, "Verified local APK unavailable.");
        return send(req, res, 200, result.data, {
          "Content-Type": "application/vnd.android.package-archive",
          "Content-Disposition": `attachment; filename="${apk.fileName}"`,
          "Content-Security-Policy": "default-src 'none'; sandbox",
        });
      });
    },
  };
}
