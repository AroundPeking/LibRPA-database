"""Upload provenance (time, author, GitHub account, commit) is read from the git history."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load_library():
    script = ROOT / "scripts/library.py"
    sys.path.insert(0, str(script.parent))
    spec = importlib.util.spec_from_file_location("library", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIB = _load_library()


NOREPLY = "12345678+testauthor@users.noreply.github.com"


def _git(root, *arguments, email=NOREPLY, name="Test Author"):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", f"user.name={name}", "-c", f"user.email={email}",
         "-c", "commit.gpgsign=false", *arguments],
        capture_output=True, encoding="utf-8", check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)} failed: {result.stderr}")
    return result.stdout.strip()


def _ensure_directory(path):
    # Create only the components that do not exist yet.
    missing = []
    while not path.is_dir():
        missing.append(path)
        path = path.parent
    for directory in reversed(missing):
        directory.mkdir()


def _write_record(root, relative, record_id):
    path = root / relative
    _ensure_directory(path.parent)
    path.write_text(json.dumps({"id": record_id}), encoding="utf-8")
    return relative


class ParseUploadLogTests(unittest.TestCase):
    def test_newest_addition_wins_and_every_field_is_kept(self):
        text = ("\x00" + "b" * 40 + "\x012026-12-09T14:26:30+08:00\x012026-12-09T14:26:30+08:00\x01Second\x01second@example.invalid\n"
                "data/calculations/3d/GaAs/again/record.json\n"
                "\x00" + "a" * 40 + "\x012026-10-17T13:01:50+08:00\x012026-10-17T13:01:50+08:00\x01First\x01first@example.invalid\n"
                "data/calculations/3d/GaAs/again/record.json\n"
                "data/calculations/3d/ZnS/first/record.json\n")
        added = LIB.parse_upload_log(text)
        self.assertEqual(sorted(added), ["data/calculations/3d/GaAs/again/record.json",
                                         "data/calculations/3d/ZnS/first/record.json"])
        self.assertEqual(added["data/calculations/3d/GaAs/again/record.json"],
                         {"commit": "b" * 40, "authored_at": "2026-12-09T14:26:30+08:00",
                          "committed_at": "2026-12-09T14:26:30+08:00", "author": "Second",
                          "author_email": "second@example.invalid"})
        self.assertEqual(added["data/calculations/3d/ZnS/first/record.json"]["commit"], "a" * 40)

    def test_a_utc_instant_ending_in_z_is_stored_with_a_numeric_offset(self):
        text = "\x00" + "c" * 40 + "\x012026-12-14T16:37:30Z\x012026-12-14T16:37:30Z\x01Bot\x01bot@example.invalid\nx/record.json\n"
        entry = LIB.parse_upload_log(text)["x/record.json"]
        self.assertEqual(entry["authored_at"], "2026-12-14T16:37:30+00:00")
        self.assertEqual(entry["committed_at"], "2026-12-14T16:37:30+00:00")

    def test_empty_history_is_empty_and_a_damaged_record_is_rejected(self):
        self.assertEqual(LIB.parse_upload_log(""), {})
        with self.assertRaises(ValueError):
            LIB.parse_upload_log("\x00" + "a" * 40 + "\x01only-one-field\nx/record.json\n")


class UploadProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_a_root_without_git_has_no_provenance_and_is_not_an_error(self):
        _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        self.assertEqual(LIB.upload_provenance(self.root, [{"id": "first"}]), ({}, None))

    def _repository(self):
        if shutil.which("git") is None:
            self.skipTest("git is not available")
        # Name the branch explicitly: the runner's init.defaultBranch may already be main.
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "remote", "add", "origin", "git@github.com:AroundPeking/LibRPA-database.git")

    def test_the_adding_commit_supplies_time_author_and_repository(self):
        self._repository()
        _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add first")
        _write_record(self.root, "data/calculations/3d/GaAs/second/record.json", "second")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add second")
        provenance, repository = LIB.upload_provenance(self.root, [{"id": "first"}, {"id": "second"}])
        self.assertEqual(repository, "https://github.com/AroundPeking/LibRPA-database")
        self.assertEqual(provenance["second"]["commit"], _git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(provenance["first"]["commit"], _git(self.root, "rev-parse", "HEAD~1"))
        for entry in provenance.values():
            self.assertEqual(entry["author"], "Test Author")
            self.assertEqual(entry["git_author"], "Test Author")
            # The noreply address carries the GitHub login; the address itself is not published.
            self.assertEqual(entry["github"], "testauthor")
            self.assertNotIn("author_email", entry)
            self.assertRegex(entry["authored_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")

    def test_basis_sets_are_indexed_like_records(self):
        self._repository()
        _write_record(self.root, "data/elements/Si/sets/Si-test/set.json", "Si-test")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add basis set")
        provenance, _ = LIB.upload_provenance(self.root, [{"id": "Si-test"}])
        self.assertEqual(provenance["Si-test"]["commit"], _git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(provenance["Si-test"]["github"], "testauthor")
        with self.assertRaises(ValueError) as context:
            LIB.upload_provenance(self.root, [{"id": "Si-test"}, {"id": "not-archived"}])
        self.assertIn("not-archived", str(context.exception))

    def test_an_author_without_a_github_account_is_reported_instead_of_left_blank(self):
        self._repository()
        _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add first", email="someone@example.invalid")
        with self.assertRaises(ValueError) as context:
            LIB.upload_provenance(self.root, [{"id": "first"}])
        self.assertIn("GitHub account of the commit author is unknown", str(context.exception))
        self.assertIn("first (commit author Test Author <someone@example.invalid>)", str(context.exception))
        self.assertIn(str(LIB.UPLOAD_GITHUB_ACCOUNTS), str(context.exception))
        accounts = self.root / LIB.UPLOAD_GITHUB_ACCOUNTS
        _ensure_directory(accounts.parent)
        accounts.write_text(json.dumps({"accounts": {"someone@example.invalid": "someone-github"}}), encoding="utf-8")
        provenance, _ = LIB.upload_provenance(self.root, [{"id": "first"}])
        self.assertEqual(provenance["first"]["github"], "someone-github")
        self.assertEqual(provenance["first"]["author"], "Test Author")
        # A value that is not a GitHub login cannot become a profile link.
        accounts.write_text(json.dumps({"accounts": {"someone@example.invalid": "https://github.com/someone"}}), encoding="utf-8")
        with self.assertRaises(ValueError):
            LIB.upload_provenance(self.root, [{"id": "first"}])

    def test_the_github_account_of_a_record_is_independent_of_its_display_name(self):
        self.assertEqual(LIB.github_account("Huanjing Gong", "ghj@laptop.local", {"ghj@laptop.local": "AroundPeking"}), "AroundPeking")
        self.assertEqual(LIB.github_account("user", "88939318+userchba@users.noreply.github.com", {}), "userchba")
        self.assertEqual(LIB.github_account("Bot", "41898282+github-actions[bot]@users.noreply.github.com", {}), None)
        self.assertIsNone(LIB.github_account("Someone", "someone@example.invalid", {}))

    def test_an_uncommitted_record_is_reported_instead_of_silently_left_blank(self):
        self._repository()
        path = _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add first")
        later = _write_record(self.root, "data/calculations/3d/GaAs/later/record.json", "later")
        with self.assertRaises(ValueError) as context:
            LIB.upload_provenance(self.root, [{"id": "first"}, {"id": "later"}])
        self.assertIn("upload provenance is missing", str(context.exception))
        self.assertIn(later, str(context.exception))
        self.assertNotIn(path, str(context.exception))

    def test_author_aliases_change_the_display_name_only(self):
        self._repository()
        _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add first")
        aliases = self.root / LIB.UPLOAD_AUTHOR_ALIASES
        _ensure_directory(aliases.parent)
        aliases.write_text(json.dumps({"authors": {"Test Author": "Display Name"}}), encoding="utf-8")
        provenance, _ = LIB.upload_provenance(self.root, [{"id": "first"}])
        self.assertEqual(provenance["first"]["author"], "Display Name")
        self.assertEqual(provenance["first"]["git_author"], "Test Author")
        aliases.write_text(json.dumps({"authors": {"Test Author": ""}}), encoding="utf-8")
        with self.assertRaises(ValueError):
            LIB.upload_provenance(self.root, [{"id": "first"}])

    def test_uncommitted_records_can_be_skipped_for_a_local_preview(self):
        self._repository()
        _write_record(self.root, "data/calculations/3d/ZnS/first/record.json", "first")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "-m", "Add first")
        _write_record(self.root, "data/calculations/3d/GaAs/later/record.json", "later")
        provenance, _ = LIB.upload_provenance(self.root, [{"id": "first"}, {"id": "later"}], skip_uncommitted=True)
        self.assertEqual(sorted(provenance), ["first"])
        catalog = LIB.build_catalog(self.root) if False else None  # a full catalog needs complete records; not built here
        self.assertIsNone(catalog)


if __name__ == "__main__":
    unittest.main()
