import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { copyFile, mkdtemp, mkdir, writeFile, rm, symlink } from "node:fs/promises";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { resolveDownload } from "../src/download.js";
import { localDownloadPlugin } from "../scripts/local-download-plugin.mjs";
import { checkRelease } from "../scripts/release-check.mjs";

const payload = Buffer.from("signed APK fixture bytes");
const manifest = {
  apk: {
    fileName: "xiaowa-test-release.apk",
    bytes: payload.length,
    sha256: createHash("sha256").update(payload).digest("hex"),
    publiclyApproved: false,
    publicUrl: null,
    publishedAt: null,
    localPreview: {
      enabled: true,
      repositoryRelativePath: "mobile/artifacts/xiaowa-test-release.apk",
      route: "/__local-downloads/xiaowa-test-release.apk",
      loopbackOnly: true,
      includeInPublicBuild: false,
    },
  },
};
const apkRoute = "/__local-downloads/xiaowa-test-release.apk";
const statusRoute = "/__local-downloads/status";

test("production keeps an unapproved APK disabled even when localhost has a verified file", () => {
  const result = resolveDownload(manifest, {
    dev: false, hostname: "localhost", localStatus: { available: true },
  });
  assert.equal(result.available, false);
  assert.equal(result.href, null);
  assert.equal(result.isPublic, false);
  assert.equal(result.label, "下载 Android APK");
  assert.match(result.note, /公开|发布/);
});

test("local UI waits for the real file verification before enabling its fixed route", () => {
  for (const localStatus of [undefined, { available: false }]) {
    const result = resolveDownload(manifest, { dev: true, hostname: "127.0.0.1", localStatus });
    assert.equal(result.available, false);
    assert.equal(result.href, null);
    assert.equal(result.label, "下载 Android APK");
    assert.ok(result.note.length > 0);
  }
  const result = resolveDownload(manifest, {
    dev: true, hostname: "127.0.0.1", localStatus: { available: true },
  });
  assert.equal(result.available, true);
  assert.equal(result.href, apkRoute);
  assert.equal(result.isPublic, false);
  assert.match(result.note, /本地/);
});

test("local UI never enables APKs on non-loopback hostnames", () => {
  for (const hostname of ["example.test", "192.168.1.5", "localhost.example.test", "127.0.0.1.example.test", "127.999.0.1", ""]) {
    assert.equal(resolveDownload(manifest, {
      dev: true, hostname, localStatus: { available: true },
    }).available, false, hostname);
  }
  for (const hostname of ["localhost", "127.0.0.1", "127.0.0.2", "::1", "[::1]"]) {
    assert.equal(resolveDownload(manifest, {
      dev: true, hostname, localStatus: { available: true },
    }).available, true, hostname);
  }
});

test("public downloads require approval and a usable HTTPS URL together", () => {
  const approved = structuredClone(manifest);
  approved.apk.publiclyApproved = true;
  approved.apk.publicUrl = "https://downloads.example.test/xiaowa.apk";
  const result = resolveDownload(approved, { dev: false, hostname: "example.test" });
  assert.equal(result.available, true);
  assert.equal(result.href, "https://downloads.example.test/xiaowa.apk");
  assert.equal(result.isPublic, true);
  for (const publicUrl of [null, "", "javascript:alert(1)", "http://example.test/app.apk", "https://localhost/app.apk", "/__local-downloads/app.apk", "https://user:password@example.test/app.apk"]) {
    approved.apk.publicUrl = publicUrl;
    assert.equal(resolveDownload(approved, { dev: false }).available, false, String(publicUrl));
  }
  approved.apk.publiclyApproved = false;
  approved.apk.publicUrl = "https://downloads.example.test/xiaowa.apk";
  assert.equal(resolveDownload(approved, { dev: false }).available, false);
});

test("local UI rejects disabled or unsafe manifest routes", () => {
  for (const change of [
    { enabled: false }, { loopbackOnly: false }, { includeInPublicBuild: true },
    { route: "/__local-downloads/../secret.apk" }, { route: "https://example.test/app.apk" },
  ]) {
    const altered = structuredClone(manifest);
    Object.assign(altered.apk.localPreview, change);
    assert.equal(resolveDownload(altered, {
      dev: true, hostname: "localhost", localStatus: { available: true },
    }).available, false);
  }
});

async function withServer(t, options = {}) {
  const repositoryRoot = await mkdtemp(path.join(tmpdir(), "xiaowa-download-"));
  await mkdir(path.join(repositoryRoot, "mobile/artifacts"), { recursive: true });
  const filePath = path.join(repositoryRoot, "mobile/artifacts/xiaowa-test-release.apk");
  if (!options.missing) await writeFile(filePath, options.payload ?? payload);
  let middleware;
  localDownloadPlugin({ repositoryRoot, manifest: options.manifest ?? manifest }).configureServer({
    middlewares: { use(handler) { middleware = handler; } },
  });
  const server = http.createServer((req, res) => {
    if (options.remoteAddress) Object.defineProperty(req.socket, "remoteAddress", { value: options.remoteAddress });
    middleware(req, res, () => { res.writeHead(418); res.end("unrelated app route"); });
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  t.after(async () => {
    await new Promise((resolve) => server.close(resolve));
    await rm(repositoryRoot, { recursive: true, force: true });
  });
  const request = (route, { method = "GET", host = "127.0.0.1" } = {}) => new Promise((resolve, reject) => {
    const req = http.request({ hostname: "127.0.0.1", port: server.address().port, path: route, method, headers: { host } }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on("error", reject);
    req.end();
  });
  return { request, repositoryRoot, filePath };
}

test("verified APK GET/HEAD and status serve the real file without exposing a filesystem path", async (t) => {
  const { request } = await withServer(t);
  const status = await request(statusRoute);
  assert.equal(status.status, 200);
  assert.deepEqual(JSON.parse(status.body), { available: true, reason: "verified" });
  assert.equal(status.headers["cache-control"], "no-store");
  const downloaded = await request(apkRoute);
  assert.equal(downloaded.status, 200);
  assert.deepEqual(downloaded.body, payload);
  assert.equal(downloaded.headers["content-type"], "application/vnd.android.package-archive");
  assert.equal(downloaded.headers["content-length"], String(payload.length));
  assert.match(downloaded.headers["content-disposition"], /attachment; filename="xiaowa-test-release\.apk"/);
  for (const route of [apkRoute, statusRoute]) {
    const head = await request(route, { method: "HEAD" });
    assert.equal(head.status, 200);
    assert.equal(head.body.length, 0);
    assert.ok(Number(head.headers["content-length"]) > 0);
  }
});

test("missing APK makes metadata unavailable and download return 404", async (t) => {
  const { request } = await withServer(t, { missing: true });
  assert.deepEqual(JSON.parse((await request(statusRoute)).body), { available: false, reason: "missing" });
  assert.equal((await request(apkRoute)).status, 404);
});

test("same-size hash mismatch is blocked and changed files are rechecked after a successful request", async (t) => {
  const { request, filePath } = await withServer(t);
  assert.equal((await request(apkRoute)).status, 200);
  await writeFile(filePath, Buffer.alloc(payload.length, 65));
  assert.deepEqual(JSON.parse((await request(statusRoute)).body), { available: false, reason: "integrity-mismatch" });
  assert.equal((await request(apkRoute)).status, 409);
});

test("size mismatch is blocked before offering a download", async (t) => {
  const { request } = await withServer(t, { payload: Buffer.from("short") });
  assert.deepEqual(JSON.parse((await request(statusRoute)).body), { available: false, reason: "integrity-mismatch" });
  assert.equal((await request(apkRoute)).status, 409);
});

test("both metadata and APK require a loopback Host header", async (t) => {
  const { request } = await withServer(t);
  for (const host of ["evil.example", "192.168.1.5:4173", "localhost.evil.example", "user@localhost", "localhost/evil"]) {
    for (const route of [apkRoute, statusRoute]) {
      assert.equal((await request(route, { host })).status, 403, host);
    }
  }
  assert.equal((await request(statusRoute, { host: "[::1]:4173" })).status, 200);
});

test("a loopback Host cannot authorize a non-loopback socket peer", async (t) => {
  const { request } = await withServer(t, { remoteAddress: "192.168.1.50" });
  for (const route of [apkRoute, statusRoute]) assert.equal((await request(route, { host: "localhost" })).status, 403);
});

test("IPv4-mapped loopback socket peers remain available", async (t) => {
  const { request } = await withServer(t, { remoteAddress: "::ffff:127.0.0.1" });
  assert.equal((await request(statusRoute)).status, 200);
});

test("download namespace rejects traversal and unknown routes rather than falling back to the app", async (t) => {
  const { request } = await withServer(t);
  for (const route of ["/__local-downloads/../secret.apk", "/__local-downloads/%2e%2e/secret.apk", "/__local-downloads/%2fetc/passwd", "/__local-downloads/other.apk", "/__local-downloads%2fstatus"]) {
    assert.equal((await request(route)).status, 404, route);
  }
  assert.equal((await request("/features")).status, 418);
  assert.equal((await request(`${apkRoute}?download=1`)).status, 200);
});

test("download endpoints reject writes with Allow GET, HEAD", async (t) => {
  const { request } = await withServer(t);
  for (const route of [apkRoute, statusRoute]) {
    const response = await request(route, { method: "POST" });
    assert.equal(response.status, 405);
    assert.equal(response.headers.allow, "GET, HEAD");
  }
});

test("manifest path traversal and symlinks never expose files outside the fixed APK location", async (t) => {
  const altered = structuredClone(manifest);
  altered.apk.localPreview.repositoryRelativePath = "../private.apk";
  const unsafe = await withServer(t, { manifest: altered });
  assert.deepEqual(JSON.parse((await unsafe.request(statusRoute)).body), { available: false, reason: "invalid-manifest" });
  assert.notEqual((await unsafe.request(apkRoute)).status, 200);

  const linked = await withServer(t, { missing: true });
  const alternatePath = path.join(linked.repositoryRoot, "private.apk");
  await writeFile(alternatePath, payload);
  await symlink(alternatePath, linked.filePath);
  assert.deepEqual(JSON.parse((await linked.request(statusRoute)).body), { available: false, reason: "invalid-path" });
  assert.notEqual((await linked.request(apkRoute)).status, 200);
});

const readyResources = structuredClone(manifest);
Object.assign(readyResources.apk, {
  publiclyApproved: true, publicUrl: "https://downloads.example.test/xiaowa.apk", publishedAt: "2026-11-18",
});
const readySupport = { publicContact: "support@example.test", missingFields: [{ id: "operator", label: "运营主体", value: "示例团队" }] };
const readyPrivacy = { formalPolicyUrl: "https://example.test/privacy", missingFields: [{ id: "privacyContact", label: "隐私联系渠道", value: "privacy@example.test" }] };

test("release check blocks approval, public URLs, and contact material gaps", () => {
  assert.deepEqual(checkRelease({ resources: readyResources, support: readySupport, privacy: readyPrivacy }), []);
  const unapproved = structuredClone(readyResources);
  unapproved.apk.publiclyApproved = false;
  assert.ok(checkRelease({ resources: unapproved, support: readySupport, privacy: readyPrivacy }).some((message) => /公开.*批准|审批/.test(message)));
  const noUrl = structuredClone(readyResources);
  noUrl.apk.publicUrl = null;
  assert.ok(checkRelease({ resources: noUrl, support: readySupport, privacy: readyPrivacy }).some((message) => /URL|下载地址/.test(message)));
  assert.ok(checkRelease({ resources: readyResources, support: { publicContact: null, missingFields: [{ label: "运营主体", value: null }] }, privacy: readyPrivacy }).some((message) => /联系|运营主体/.test(message)));
  assert.ok(checkRelease({ resources: readyResources, support: readySupport, privacy: { formalPolicyUrl: null, missingFields: [{ label: "隐私联系渠道", value: null }] } }).some((message) => /隐私/.test(message)));
});

test("release CLI fails unapproved content and succeeds complete content independently of the working directory", async (t) => {
  const repo = await mkdtemp(path.join(tmpdir(), "xiaowa-release-check-"));
  const fixture = path.join(repo, "website");
  t.after(() => rm(repo, { recursive: true, force: true }));
  for (const directory of ["scripts", "src", "content", "dist/client/downloads", "../mobile/artifacts"]) {
    await mkdir(path.join(fixture, directory), { recursive: true });
  }
  await writeFile(path.join(fixture, "package.json"), JSON.stringify({ type: "module" }));
  for (const file of ["scripts/release-check.mjs", "scripts/latest-manifest.mjs", "src/download.js"]) {
    await copyFile(new URL(`../${file}`, import.meta.url), path.join(fixture, file));
  }
  const runCheck = () => spawnSync(process.execPath, [path.join(fixture, "scripts/release-check.mjs")], { cwd: tmpdir(), encoding: "utf8" });
  await writeFile(path.join(fixture, "content/resources.json"), JSON.stringify(manifest));
  await writeFile(path.join(fixture, "content/support.json"), JSON.stringify({ publicContact: null, missingFields: [{ label: "运营主体", value: null }] }));
  await writeFile(path.join(fixture, "content/privacy-summary.json"), JSON.stringify(readyPrivacy));
  const run = runCheck();
  assert.equal(run.status, 1);
  assert.match(run.stderr, /公开.*批准|审批/);
  assert.match(run.stderr, /联系|运营主体/);
  const fileName = "xiaowa-1.3.17-release.apk";
  const builtLatest = { versionName: "1.3.17", versionCode: 26, fileName,
    apkUrl: `https://xn--fiqy8y78zk5k.com/downloads/${fileName}`, sha256: manifest.apk.sha256,
    size: payload.length, publishedAt: "2026-11-29T13:00:00Z", releaseNotes: ["更新说明"] };
  const releaseResources = { apk: { ...readyResources.apk, version: "1.3.17", versionCode: 26, fileName,
    publicUrl: builtLatest.apkUrl, publishedAt: builtLatest.publishedAt, releaseNotes: ["更新说明"],
    localPreview: { ...manifest.apk.localPreview, route: `/__local-downloads/${fileName}`,
      repositoryRelativePath: `mobile/artifacts/${fileName}` } } };
  const manifestPath = path.join(fixture, "dist/client/downloads/latest.json");
  const apkPath = path.join(repo, "mobile/artifacts", fileName);
  await writeFile(path.join(fixture, "content/resources.json"), JSON.stringify(releaseResources));
  await writeFile(path.join(fixture, "content/support.json"), JSON.stringify(readySupport));
  await writeFile(apkPath, payload);
  assert.equal(runCheck().status, 1);
  await writeFile(manifestPath, JSON.stringify({ ...builtLatest, versionCode: 25 }));
  assert.match(runCheck().stderr, /latest.json.*不一致/);
  await writeFile(manifestPath, JSON.stringify(builtLatest));
  const ready = runCheck();
  assert.equal(ready.status, 0);
  assert.equal(ready.stderr, "");
  assert.match(ready.stdout, /实际 APK 校验通过/);
  await writeFile(apkPath, Buffer.alloc(payload.length));
  assert.match(runCheck().stderr, /SHA-256.*不一致/);
});
