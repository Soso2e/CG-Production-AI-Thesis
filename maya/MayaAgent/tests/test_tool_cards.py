"""Registration and differential checks for inert tool metadata."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from MayaAgent.scripts.tool_cards import ToolCardCatalog


class ToolCardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = ToolCardCatalog(self.root / "catalog")

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_sonatools_version_and_packaged_entry_changes(self):
        data = {"name": "cv_scaler", "display_name": "CV Scaler", "version": "2.0.0"}
        info = self.write("cv_scaler/tool_info.json", json.dumps(data))
        self.write("cv_scaler/__init__.py", "raise RuntimeError('never import')")
        main = self.write("cv_scaler/main.py", "original")
        original = self.catalog.register(info)
        self.assertEqual(original.card.id, "sonatools.cv_scaler")
        self.assertEqual(self.catalog.check()[0][0].status, "登録時と一致")

        self.write("cv_scaler/tool_info.json", json.dumps({**data, "version": "2.1.0"}))
        main.unlink()
        checked, errors = ToolCardCatalog(self.catalog.directory).check(verify_contents=True)
        self.assertFalse(errors)
        self.assertEqual(checked[0].card.version, "2.0.0")
        self.assertEqual(checked[0].observed_version, "2.1.0")
        self.assertEqual(dict(checked[0].changes), {info.resolve(): "変更あり", main.resolve(): "ファイルなし"})

    def test_mel_manifest_and_independent_unregistered_python(self):
        mel = self.write("AriExample.mel", "// opens an option window")
        options = self.write("AriExampleOptions.mel", "// options")
        card = {
            "schema_version": 1, "id": "ari.example", "name": "Ari Example", "kind": "mel",
            "aliases": ["UV整列"], "files": [mel.name, options.name],
        }
        manifest = self.write("tool_card.json", json.dumps(card))
        self.catalog.register(manifest)
        python = self.write("private_tool.py", "raise RuntimeError('never import')")
        raw = self.catalog.register(python, name="私のツール", description="個別書き出し")
        same_name = self.write("elsewhere/private_tool.py", "# another tool")
        self.assertNotEqual(raw.key, self.catalog.register(same_name).key)
        self.assertEqual(raw.card.description, "個別書き出し")

        before = options.stat()
        options.write_text("// Options", encoding="utf-8")
        os.utime(options, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertTrue(all(item.status == "登録時と一致" for item in self.catalog.check()[0]))
        rows, errors = self.catalog.check(verify_contents=True)
        self.assertFalse(errors)
        self.assertEqual(
            {item.card.id: item.changes for item in rows if item.changes},
            {"ari.example": ((options.resolve(), "変更あり"),)},
        )
        self.catalog.register(manifest)
        self.assertTrue(all(not item.changes for item in self.catalog.check(verify_contents=True)[0]))

    def test_invalid_registration_keeps_previous_card_and_other_records(self):
        self.write("package/entry.py", "# entry")
        data = {"schema_version": 1, "id": "test.entry", "name": "Entry", "kind": "python", "files": ["entry.py"]}
        manifest = self.write("package/tool_card.json", json.dumps(data))
        saved = self.catalog.register(manifest)
        self.write("package/tool_card.json", json.dumps({**data, "files": ["../outside.py"]}))
        with self.assertRaises(ValueError):
            self.catalog.register(manifest)
        (self.catalog.directory / "invalid.json").write_text("{}", encoding="utf-8")
        rows, errors = self.catalog.check(verify_contents=True)
        self.assertEqual([row.key for row in rows], [saved.key])
        self.assertEqual(rows[0].status, "変更あり")
        self.assertEqual(len(errors), 1)
