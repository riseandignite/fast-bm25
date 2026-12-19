"""Run with python3 -m unittest discover -s tests. No benchmarks or downloads."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_field_limit_matches_oracle(self):
        path = self.root / "text.bin"
        term = "x" * ((1 << 20) - 1)
        run.prepare.encode([[term]])
        run.prepare.documents(path, 1, [[term]])
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            run.prepare.encode([[term + "x"]])
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            run.prepare.documents(path, 1, [[term, "x"]])
        self.assertEqual(next(run.prepare.read_docs(path)), (0, [term]))

    def test_finder_file_does_not_change_inputs(self):
        with patch.object(run.prepare, "DATA", self.root):
            first = run.prepare.prepare("demo", None)
            (self.root / "demo/.DS_Store").touch()
            self.assertEqual(first, run.prepare.prepare("demo", None))

    def test_java_drift_is_caught_before_search(self):
        home = self.root / "jdk"
        vm = "libjvm.dylib" if run.platform.system() == "Darwin" else "libjvm.so"
        files = [home / "bin/java", home / "lib/modules", home / "lib/server" / vm]
        for path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"original")
        files[0].chmod(0o755)
        for name in ("wiki", "scidocs"):
            (self.root / name).mkdir()
            (self.root / name / "metadata.json").write_text("{}")
        self.enterContext(patch.dict(os.environ, JAVA_HOME=str(home)))
        self.enterContext(patch.object(run, "DATA", self.root))
        self.enterContext(patch.object(run.measure, "validate"))
        self.enterContext(patch.object(run.measure, "signatures", return_value={}))
        self.enterContext(patch.object(run.host, "host", return_value={}))
        launch = self.enterContext(patch.object(run.measure, "run"))
        self.enterContext(patch.object(run.records, "read_raw"))
        run.lock(self.root)
        for path in files:
            with self.subTest(path=path):
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "Java runtime differs"):
                    run.one(self.root, "wiki", "A", "lucene")
                path.write_bytes(b"original")
        launch.assert_not_called()
        run.one(self.root, "wiki", "A", "bp")
        launch.assert_called_once()

    def test_retry_report_without_repeating_calls(self):
        def job(root, name, direction, engine):
            if engine == "oracle":
                out = root / name / "oracle.bin"
            else:
                out = run.measure.directory(root, name, engine, direction) / "run.json"
            out.parent.mkdir(parents=True)
            out.touch()

        def assemble(root, cache, out):
            (out / "report").write_bytes((cache / "data").read_bytes())

        source = self.root / "cache"
        source.mkdir()
        (self.root / "lock.json").write_text("{}")
        with patch.object(run, "one", side_effect=job) as execute:
            for i, args in enumerate(run.jobs(), 1):
                run.step(self.root, i, *args)
            self.assertEqual(execute.call_count, 22)
        evidence = self.root / "evidence"
        with patch.object(run, "one") as repeat, patch.object(run, "assemble", assemble):
            with self.assertRaises(FileNotFoundError):
                run.advance(self.root, source)
            self.assertFalse(evidence.exists())
            (source / "data").write_bytes(b"ready")
            run.advance(self.root, source)
            self.assertEqual((evidence / "report").read_bytes(), b"ready")
            with self.assertRaisesRegex(ValueError, "fresh evidence"):
                run.advance(self.root, source)
            repeat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
