"""Exercise release verification with synthetic responses; never contact a server."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://xn--fiqy8y78zk5k.com"
APK = "downloads/xiaowa-1.3.17-release.apk"
LATEST = "downloads/latest.json"


class PublicVerifierTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        (self.root / "scripts").mkdir()
        (self.root / "content").mkdir()
        for name in ("verify-public-site.py", "verify-domain-aliases.py", "latest_manifest.py"):
            shutil.copyfile(ROOT / "scripts" / name, self.root / "scripts" / name)
        (self.root / "content/screenshots.json").write_text(json.dumps({"items": [
            {"id": "first", "image": "demo-v2/first-from-catalog.webp"},
            {"id": "second", "image": "demo-v2/second.webp"},
        ]}))
        self.bodies = {
            "index.html": b"new release home", "privacy.html": b"privacy",
            "assets/demo-v2/first-from-catalog.webp": b"synthetic image",
            "assets/fonts/misans.css": b"font css", "assets/index-new.js": b"new js",
            APK: bytes(range(64)),
        }
        self.latest = {"versionName": "1.3.17", "versionCode": 26, "fileName": APK.split("/")[-1],
                       "apkUrl": ORIGIN + "/" + APK, "sha256": hashlib.sha256(self.bodies[APK]).hexdigest(),
                       "size": len(self.bodies[APK]), "publishedAt": "2026-11-29T13:00:00Z", "releaseNotes": []}
        self.bodies[LATEST] = json.dumps(self.latest).encode()
        self.manifest = self.root / "new-release.json"
        self.write_manifest()
        self.report = self.root / "report.json"

    def write_manifest(self):
        self.manifest.write_text(json.dumps({"release_id": "new-synthetic-release", "latest": self.latest, "files": {
            name: {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
            for name, body in self.bodies.items()
        }}))

    def run_public(self, legacy_status=410, tamper_image=False, static_only=False):
        def respond(request):
            if static_only:
                self.assertIn(request.method, {"GET", "HEAD"})
            path = request.url.path
            if request.url.scheme == "http":
                return httpx.Response(308, headers={"location": ORIGIN + "/"})
            if path.startswith("/assets/phone/"):
                return httpx.Response(legacy_status, content=b"withdrawn")
            key = "index.html" if path == "/" else path.lstrip("/")
            if key in self.bodies:
                body = self.bodies[key]
                if key == LATEST:
                    return httpx.Response(200, content=body, headers={"content-type": "application/json", "cache-control": "no-store"})
                if tamper_image and key.endswith("first-from-catalog.webp"):
                    body = b"wrong release image"
                if key == APK and request.method == "HEAD":
                    return httpx.Response(200, headers={"content-type": "application/vnd.android.package-archive",
                        "content-length": str(len(body)), "content-disposition": "attachment"})
                if key == APK and request.headers.get("Range"):
                    return httpx.Response(206, content=body[:32])
                return httpx.Response(200, content=body)
            if path.startswith("/api/v1/health/"):
                return httpx.Response(200, json={"status": "ok"})
            if path == "/api/v1/auth/mobile/bootstrap":
                return httpx.Response(200, json={"access_token": "synthetic-only"})
            if path == "/api/v1/chat/runs":
                return httpx.Response(200, json={"run_id": "synthetic-run", "events_url": "/chat/runs/synthetic-run/events"})
            if path.endswith("/synthetic-run/events"):
                return httpx.Response(200, text='data: {"type":"answer.completed","data":{}}\n\n')
            if path == "/api/v1/auth/logout":
                return httpx.Response(200, json={})
            if path == "/api/v1/auth/session":
                return httpx.Response(401)
            return httpx.Response(404)

        real_client = httpx.Client
        def local_client(**kwargs):
            return real_client(**kwargs, transport=httpx.MockTransport(respond))
        script = self.root / "scripts/verify-public-site.py"
        argv = [str(script), "--manifest", str(self.manifest), "--report", str(self.report)]
        if static_only:
            argv.append("--static-only")
        with patch("httpx.Client", side_effect=local_client), patch("sys.argv", argv), \
                patch("sys.path", [str(self.root / "scripts"), *sys.path]), contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(script), run_name="__main__")

    def test_current_catalog_image_and_withdrawn_paths_are_verified(self):
        self.run_public()
        report = json.loads(self.report.read_text())
        checks = {item["path"]: item for item in report["checks"]}
        self.assertEqual(checks["/assets/demo-v2/first-from-catalog.webp"]["status"], 200)
        self.assertEqual(checks["/assets/phone/first.webp"]["status"], 410)
        self.assertEqual(checks["/assets/phone/second.webp"]["status"], 410)
        self.assertEqual(report["api_chat"]["terminal"], "answer.completed")
        self.assertEqual(report["revoked_status"], 401)
        self.assertEqual(report["latest"], self.latest)

    def test_public_latest_rejects_mismatched_actual_apk(self):
        self.bodies[APK] = b"different APK"
        self.write_manifest()
        with self.assertRaisesRegex(AssertionError, "Public APK differs from latest.json"):
            self.run_public(static_only=True)

    def test_public_latest_rejects_wrong_version_even_with_matching_json_hash(self):
        self.bodies[LATEST] = json.dumps({**self.latest, "versionCode": 25}).encode()
        self.write_manifest()
        with self.assertRaisesRegex(AssertionError, "Public version metadata differs"):
            self.run_public(static_only=True)

    def test_legacy_images_must_be_gone_not_successful_or_missing(self):
        for status in (200, 404):
            with self.subTest(status=status), self.assertRaises(AssertionError):
                self.run_public(legacy_status=status)

    def test_changed_demo_bytes_fail_verification(self):
        with self.assertRaises(AssertionError):
            self.run_public(tamper_image=True)

    def test_static_only_checks_health_without_creating_an_api_session(self):
        self.run_public(static_only=True)
        report = json.loads(self.report.read_text())
        self.assertEqual(report["live"]["status"], "ok")
        self.assertEqual(report["ready"]["status"], "ok")
        self.assertNotIn("api_chat", report)

    def run_domains(self, body):
        def curl(command, **kwargs):
            Path(command[command.index("-o") + 1]).write_bytes(body)
            output = "200\n" if command[-1].startswith("https:") else "308\n" + ORIGIN + "/"
            return subprocess.CompletedProcess(command, 0, output, "")
        script = self.root / "scripts/verify-domain-aliases.py"
        with patch("subprocess.run", side_effect=curl), patch("sys.argv", [str(script),
                "--manifest", str(self.manifest), "--report", str(self.report)]), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(script), run_name="__main__")
        return result.exception.code

    def test_domain_aliases_use_the_supplied_release_manifest(self):
        self.assertEqual(self.run_domains(b"new release home"), 0)
        report = json.loads(self.report.read_text())
        self.assertTrue(report["passed"])
        self.assertEqual(len(report["checks"]), 8)

    def test_domain_aliases_reject_another_release_body(self):
        self.assertEqual(self.run_domains(b"stale release home"), 1)
        self.assertFalse(json.loads(self.report.read_text())["passed"])


if __name__ == "__main__":
    unittest.main()
