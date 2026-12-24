"""media/catalog.py: rules, init from the importer's list, check, export; compress dry-run."""
import csv
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
IPERSONA = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(IPERSONA, "media"))

import catalog   # noqa: E402
import compress  # noqa: E402


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ipersona-media-")
        self.root = os.path.join(self.tmp, "data")
        out = os.path.join(self.root, "out", "nuwan")
        os.makedirs(out)
        self.files = {}
        for name, content in (("a.jpg", b"\xff\xd8" + b"a" * 100), ("b.mp4", b"\x00\x00\x00\x18ftyp" + b"b" * 100), ("big.jpg", b"\xff\xd8" + b"z" * 200)):
            p = os.path.join(self.tmp, name)
            with open(p, "wb") as f:
                f.write(content)
            self.files[name] = p
        with open(os.path.join(out, "media_catalog.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "subject", "channel", "chat", "kind", "filename", "path", "bytes", "mtime", "referenced", "consent_level", "tags"])
            w.writeheader()
            w.writerow({"id": "id1", "subject": "nuwan", "channel": "whatsapp", "chat": "Kamani", "kind": "photo", "filename": "a.jpg", "path": self.files["a.jpg"], "bytes": 102, "mtime": "2024-12-31T00:00:00Z", "referenced": 1, "consent_level": "", "tags": "beach"})
            w.writerow({"id": "id2", "subject": "nuwan", "channel": "whatsapp", "chat": "Kamani", "kind": "video", "filename": "b.mp4", "path": self.files["b.mp4"], "bytes": 108, "mtime": "", "referenced": 0, "consent_level": "", "tags": ""})
            w.writerow({"id": "id3", "subject": "nuwan", "channel": "other", "chat": "", "kind": "document", "filename": "x.pdf", "path": "/nope.pdf", "bytes": 1, "mtime": "", "referenced": 0, "consent_level": "", "tags": ""})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = catalog.main(list(argv) + ["--root", self.root])
        return rc, buf.getvalue()

    def test_init_then_rules_then_export(self):
        rc, out = self.run_cmd("init", "--person", "nuwan", "--add", self.files["big.jpg"])
        self.assertEqual(rc, 0, out)
        path = catalog.catalog_path(self.root, "nuwan")
        rows = catalog.read_catalog(path)
        self.assertEqual(len(rows), 3)                       # document skipped, extra file added
        self.assertTrue(all(r["allowed"] == "no" for r in rows))
        self.assertEqual(rows[0]["sha256"], catalog.sha256(self.files["a.jpg"]))
        # nothing sendable yet
        rc, out = self.run_cmd("check", "--person", "nuwan")
        self.assertIn("0 sendable", out)
        # approve: a.jpg public, b.mp4 intimate without consent, big.jpg intimate with consent
        rows[0]["allowed"] = "yes"
        rows[1].update({"allowed": "yes", "explicit": "2"})
        rows[2].update({"allowed": "yes", "explicit": "3", "consent_ref": "consent-1", "tags": "Beach, night"})
        catalog.write_catalog(path, rows)
        ok, bad = catalog.sendable(catalog.read_catalog(path))
        self.assertEqual({r["id"] for r in ok}, {rows[0]["id"], rows[2]["id"]})
        self.assertIn("explicit >= 2 without consent_ref", bad[rows[1]["id"]][0])
        rc, out = self.run_cmd("check", "--person", "nuwan")
        self.assertEqual(rc, 2)
        self.assertIn("without consent_ref", out)
        # an edited file is refused
        with open(self.files["a.jpg"], "ab") as f:
            f.write(b"!")
        ok, bad = catalog.sendable(catalog.read_catalog(path))
        self.assertTrue(any("sha256" in p for p in bad.get(rows[0]["id"], [])))
        # export writes upload.sh, media.sql, catalog.json with only the sendable rows
        exp = os.path.join(self.tmp, "exp")
        rc, out = self.run_cmd("export", "--person", "nuwan", "--out", exp)
        self.assertEqual(rc, 0, out)
        sql = open(os.path.join(exp, "media.sql"), encoding="utf-8").read()
        self.assertIn(rows[2]["id"], sql)
        self.assertNotIn(rows[1]["id"], sql)
        self.assertNotIn(rows[0]["id"], sql)                 # edited → not exported
        self.assertIn("'beach,night'", sql)
        self.assertIn("consent-1", sql)
        cat = json.load(open(os.path.join(exp, "catalog.json"), encoding="utf-8"))
        self.assertEqual(len(cat["files"]), 1)
        self.assertNotIn("file", cat["files"][0])            # no local paths leave the Mac
        sh = open(os.path.join(exp, "upload.sh"), encoding="utf-8").read()
        self.assertIn("wrangler r2 object put", sh)
        self.assertIn("image/jpeg", sh)
        rc, out = self.run_cmd("stats", "--person", "nuwan")
        self.assertIn("sendable 2", out)   # stats skips the hash check on purpose (fast)

    def test_compress_dry_run_targets_only_big_files(self):
        self.run_cmd("init", "--person", "nuwan")
        path = catalog.catalog_path(self.root, "nuwan")
        rows = catalog.read_catalog(path)
        rows[0]["bytes"] = str(11 * 1024 * 1024)             # pretend a.jpg is 11 MB
        catalog.write_catalog(path, rows)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = compress.main(["--person", "nuwan", "--root", self.root, "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("sips", buf.getvalue())
        self.assertNotIn("ffmpeg -y -i", buf.getvalue())      # the small video is left alone
        self.assertEqual(len(catalog.read_catalog(path)), 2)  # dry run adds nothing


if __name__ == "__main__":
    unittest.main()
