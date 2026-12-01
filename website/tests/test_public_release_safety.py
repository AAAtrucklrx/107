"""Exercise release packaging with disposable files; never contact production."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


WEBSITE = Path(__file__).resolve().parents[1]


class PublicReleaseSafetyTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.repo = Path(self.scratch.name)
        self.root = self.repo / "website"
        self.output = self.repo / "release-test"
        self.client = self.root / "dist/client"
        self.items = [{"id": f"view-{i:02}", "image": f"demo-v2/view-{i:02}.webp"} for i in range(22)]
        self.approval = {
            "approved": True, "websiteUrl": "https://xn--fiqy8y78zk5k.com/",
            "screenshotIds": [item["id"] for item in self.items],
            "screenshotAssetDirectory": "demo-v2", "screenshotData": "fictional",
            "revokedScreenshotAuthorization": {"assetDirectory": "phone", "publiclyApproved": False},
        }
        self.manifest = {"images": []}
        for item in self.items:
            data = ("fictional fixture " + item["id"]).encode()
            self.write(self.client / "assets" / item["image"], data)
            self.manifest["images"].append({
                "file": item["image"], "kind": "app-ui-demo", "data": "fictional",
                "source": "isolated App fixture preview", "sourcePath": f"new-demo/{item['id']}.jpg",
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "width": 780, "height": 1597,
            })
        for name in ("index.html", "privacy.html", "robots.txt", "sitemap.xml", "assets/campus-1600.webp",
                     "assets/campus-960.webp", "assets/campus-640.webp", "assets/naiwa-idle.png",
                     "assets/NAIWA-LICENCE.txt", "assets/index-example.js", "assets/index-example.css",
                     "assets/fonts/misans.css", "assets/fonts/LICENSE.txt", "assets/fonts/font.woff2"):
            self.write(self.client / name, b"public fixture")
        # A stale build directory must not expand the whitelist.
        self.write(self.client / "assets/phone/old-private.webp", b"not for publication")
        self.write(self.client / "assets/source.json", b"not for publication")
        self.write(self.root / "deploy/xiaowa-domain.conf", b"server {}")
        apk = b"approved test apk"
        self.write(self.repo / "mobile/artifacts/xiaowa-1.3.15-release.apk", apk)
        self.resources = {"apk": {
            "version": "1.3.15", "versionCode": 24, "publishedAt": "2026-11-18T04:29:00Z",
            "releaseNotes": ["Test update"],
            "publiclyApproved": True, "fileName": "xiaowa-1.3.15-release.apk",
            "publicUrl": "https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.15-release.apk",
            "bytes": len(apk), "sha256": hashlib.sha256(apk).hexdigest(),
            "localPreview": {"repositoryRelativePath": "mobile/artifacts/xiaowa-1.3.15-release.apk"},
        }}
        (self.root / "scripts").mkdir(parents=True)
        for name in ("package-public-release.py", "prepare-phone-screenshots.py"):
            shutil.copyfile(WEBSITE / "scripts" / name, self.root / "scripts" / name)
        helper = WEBSITE / "scripts/latest_manifest.py"
        if helper.exists():
            shutil.copyfile(helper, self.root / "scripts" / helper.name)
        self.latest = {"versionName": "1.3.15", "versionCode": 24,
                       "publishedAt": "2026-11-18T04:29:00Z", "releaseNotes": ["Test update"],
                       "fileName": "xiaowa-1.3.15-release.apk", "size": len(apk),
                       "apkUrl": "https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.15-release.apk",
                       "sha256": hashlib.sha256(apk).hexdigest()}

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def package(self):
        shutil.rmtree(self.output, ignore_errors=True)
        for name, value in (("content/resources.json", self.resources), ("content/publication.json", self.approval),
                            ("content/screenshots.json", {"items": self.items}), ("public/assets/manifest.json", self.manifest)):
            self.write(self.root / name, json.dumps(value).encode())
        if self.latest is not None:
            self.write(self.client / "downloads/latest.json", json.dumps(self.latest).encode())
        return subprocess.run([sys.executable, str(self.root / "scripts/package-public-release.py"),
                               "--output", str(self.output)], capture_output=True, text=True)

    def assert_rejected(self):
        result = self.package()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse((self.output / "website.tar.gz").exists())

    def test_publishes_all_22_demo_images_but_excludes_private_files(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(self.output / "website.tar.gz") as archive:
            names = archive.getnames()
        self.assertEqual(len([name for name in names if name.startswith("assets/demo-v2/")]), 22)
        self.assertFalse(any("phone/" in name or name.endswith("source.json") for name in names))
        self.assertIn("downloads/xiaowa-1.3.15-release.apk", names)

    def test_packages_the_built_update_manifest_and_pins_its_metadata(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(self.output / "website.tar.gz") as archive:
            with archive.extractfile("downloads/latest.json") as update:
                self.assertEqual(json.load(update), self.latest)
        receipt = json.loads((self.output / "release-manifest.json").read_text())
        self.assertEqual(receipt["latest"], self.latest)

    def test_rejects_an_update_manifest_from_a_stale_build(self):
        self.latest["versionCode"] = 23
        self.assert_rejected()

    def test_rejects_a_missing_update_manifest(self):
        self.latest = None
        self.assert_rejected()

    def test_rejects_nonfictional_or_wrong_directory_authorization(self):
        baseline = copy.deepcopy(self.approval)
        for key, value in (("screenshotData", "actual"), ("screenshotAssetDirectory", "phone")):
            with self.subTest(key=key):
                self.approval = {**baseline, key: value}
                self.assert_rejected()
                shutil.rmtree(self.output, ignore_errors=True)

    def test_rejects_missing_or_reinstated_old_screenshot_revocation(self):
        for value in (None, {"assetDirectory": "phone", "publiclyApproved": True}):
            with self.subTest(value=value):
                self.approval["revokedScreenshotAuthorization"] = value
                self.assert_rejected()
                shutil.rmtree(self.output, ignore_errors=True)

    def test_rejects_missing_or_duplicate_demo_provenance(self):
        baseline = copy.deepcopy(self.manifest["images"])
        for images in (baseline[:-1], baseline + [baseline[0]]):
            with self.subTest(count=len(images)):
                self.manifest["images"] = images
                self.assert_rejected()
                shutil.rmtree(self.output, ignore_errors=True)

    def test_rejects_missing_view_even_if_approval_and_manifest_also_omit_it(self):
        self.items.pop()
        self.approval["screenshotIds"].pop()
        self.manifest["images"].pop()
        self.assert_rejected()

    def test_rejects_revoked_phone_record_left_in_the_asset_manifest(self):
        self.manifest["images"].append({"file": "phone/old-private.webp"})
        self.assert_rejected()

    def test_rejects_incomplete_or_non_demo_provenance(self):
        original = copy.deepcopy(self.manifest["images"][0])
        for key in ("kind", "data", "source", "sourcePath", "width", "height"):
            with self.subTest(key=key):
                self.manifest["images"][0] = {k: v for k, v in original.items() if k != key}
                self.assert_rejected()
                shutil.rmtree(self.output, ignore_errors=True)

    def test_rejects_old_phone_paths_in_catalog_or_demo_source(self):
        self.items[0]["image"] = "phone/old-private.webp"
        self.assert_rejected()
        shutil.rmtree(self.output, ignore_errors=True)
        self.items[0]["image"] = "demo-v2/view-00.webp"
        self.manifest["images"][0]["sourcePath"] = "/private/phone/view-00.jpg"
        self.assert_rejected()

    def test_rejects_stale_bundle_that_still_displays_phone_images(self):
        for image in (b"phone/old-private.webp", b"/assets/phone/old-private.webp", br"phone\/old-private.webp"):
            with self.subTest(image=image):
                self.write(self.client / "assets/index-example.js", b'const image="' + image + b'";')
                self.assert_rejected()

    def test_rejects_changed_demo_image_bytes(self):
        self.write(self.client / "assets/demo-v2/view-00.webp", b"changed image")
        self.assert_rejected()

    def test_retired_phone_command_never_prepares_or_checks_private_inputs(self):
        for flags in ([], ["--check"]):
            with self.subTest(flags=flags):
                result = subprocess.run([sys.executable, str(self.root / "scripts/prepare-phone-screenshots.py"),
                                         "--source-dir", str(self.repo / "private-input"), *flags],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("revoked", result.stderr.lower())
                self.assertFalse((self.root / "public/assets/phone").exists())


if __name__ == "__main__":
    unittest.main()
