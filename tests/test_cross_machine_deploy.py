"""Regression for tools/deploy/Invoke-CrossMachineCheck.ps1 and the cross-machine SOP documents.

Each test builds a throwaway Git repository and Dune home under a temporary directory, so the
live ~/.dune-hooks, the live Claude/Codex settings and any peer host are never touched.
The peer alias used for the unreachable case ends in .invalid and cannot resolve.
"""

import json
import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "deploy" / "Invoke-CrossMachineCheck.ps1"
SOP = ROOT / "CROSS-MACHINE-DEPLOYMENT-SOP.md"
CHECKLIST = ROOT / "CROSS-MACHINE-WEEKLY-CHECKLIST.md"
FAKE_CORE = "VERSION = '0.1.0'\nimport sys\nif '--version' in sys.argv:\n    print(VERSION)\n"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


class CrossMachineCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.home = base / "dune-home"
        (self.repo / "src" / "dune_hooks").mkdir(parents=True)
        core_text = FAKE_CORE.encode("utf-8")
        (self.repo / "src" / "dune_hooks" / "core.py").write_bytes(core_text)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "fixture")
        sha = hashlib.sha256(core_text).hexdigest()
        release = self.home / "releases" / sha
        release.mkdir(parents=True)
        (release / "core.py").write_bytes(core_text)
        (self.home / "installation.json").write_text(
            json.dumps({"schemaVersion": 1, "agents": {}, "claudeProjects": {
                "p": {"core": str(release / "core.py")}}}), encoding="utf-8")
        self.lease = self.home / "deploy-lease.json"

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self, *extra, alias=None):
        cmd = ["pwsh", "-NoProfile", "-File", str(SCRIPT), "-RepoRoot", str(self.repo),
               "-DuneHome", str(self.home), "-Machine", "testbox", "-Json"]
        if alias:
            cmd += ["-RemoteAlias", alias, "-RemoteTimeoutSeconds", "2"]
        cmd += list(extra)
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
        data = None
        if proc.stdout.strip().startswith("{"):
            data = json.loads(proc.stdout)
        return proc.returncode, data, proc.stderr

    def write_lease(self, payload):
        self.lease.write_text(json.dumps(payload), encoding="utf-8")

    # --- read-only facts -------------------------------------------------------------------

    def test_clean_fixture_reports_intact_core_and_remote_not_configured(self):
        code, data, _ = self.run_check()
        self.assertNotEqual(code, 3)
        self.assertEqual(data["repo"]["dirtyPaths"], 0)
        self.assertEqual(data["repo"]["head"], data["repo"]["mainHead"])
        self.assertTrue(data["installed"][0]["intact"])
        self.assertTrue(data["installed"][0]["matchesRepoCore"])
        self.assertEqual(data["smoke"]["exit"], 0)
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")  # absent locally, peer not configured
        self.assertEqual(data["remote"]["state"], "NOT-CONFIGURED")

    def test_dirty_working_tree_is_drift(self):
        (self.repo / "untracked.txt").write_text("x", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertEqual(code, 2)
        self.assertTrue(any("working tree dirty" in d for d in data["drift"]))

    def test_tampered_installed_core_is_drift(self):
        target = next((self.home / "releases").glob("*/core.py"))
        target.write_text(FAKE_CORE + "# tampered\n", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertFalse(data["installed"][0]["intact"])
        self.assertTrue(any("mismatch" in d for d in data["drift"]))
        self.assertEqual(code, 2)

    def test_head_not_on_main_is_drift(self):
        _git(self.repo, "checkout", "-q", "-b", "codex/side")
        (self.repo / "more.txt").write_text("y", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "side")
        code, data, _ = self.run_check()
        self.assertTrue(any("differs from main" in d for d in data["drift"]))

    # --- lease: decisions ------------------------------------------------------------------

    def test_lease_held_by_other_blocks_check(self):
        self.write_lease({"holder": "othermachine"})
        code, data, _ = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(data["verdict"], "BLOCKED")
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")

    def test_unreadable_lease_blocks(self):
        self.lease.write_text("not json", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["decision"], "UNREADABLE")

    def test_released_local_lease_is_still_unverified_without_peer_record(self):
        self.write_lease({"released": True, "releasedBy": "testbox"})
        code, data, _ = self.run_check()
        self.assertEqual(data["lease"]["local"], "RELEASED")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertNotEqual(code, 3)

    # --- lease: writes ---------------------------------------------------------------------

    def test_acquire_refused_while_peer_state_unverified(self):
        code, data, _ = self.run_check("-Action", "AcquireLease")
        self.assertEqual(code, 3)
        self.assertIn("refused", data["lease"]["actionResult"])
        self.assertFalse(self.lease.exists())

    def test_override_without_authorization_is_usage_error(self):
        code, _, err = self.run_check("-Action", "AcquireLease", "-Override")
        self.assertEqual(code, 4)
        self.assertIn("AuthorizedBy", err)
        self.assertFalse(self.lease.exists())

    def test_acquire_with_authorized_override_records_holder_and_authority(self):
        code, data, _ = self.run_check("-Action", "AcquireLease", "-Override", "-AuthorizedBy", "HH")
        self.assertEqual(code, 0)
        record = json.loads(self.lease.read_text(encoding="utf-8"))
        self.assertEqual(record["holder"], "testbox")
        self.assertEqual(record["overrideBy"], "HH")

    def test_release_by_non_holder_is_refused_and_file_unchanged(self):
        self.write_lease({"holder": "othermachine"})
        before = self.lease.read_text(encoding="utf-8")
        code, _, _ = self.run_check("-Action", "ReleaseLease")
        self.assertEqual(code, 3)
        self.assertEqual(self.lease.read_text(encoding="utf-8"), before)

    def test_holder_can_release_own_lease(self):
        self.run_check("-Action", "AcquireLease", "-Override", "-AuthorizedBy", "HH")
        code, _, _ = self.run_check("-Action", "ReleaseLease")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(self.lease.read_text(encoding="utf-8"))["released"])

    # --- remote offline: NOT RUN, never presumed released ---------------------------------

    def test_unreachable_peer_is_not_run_and_never_presumed_released(self):
        code, data, _ = self.run_check(alias="dune-sop-test.invalid")
        self.assertEqual(data["remote"]["state"], "UNREACHABLE")
        self.assertEqual(data["lease"]["remote"], "UNREACHABLE")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertNotEqual(code, 3)  # read-only check is not blocked by a missing peer

    def test_unreachable_peer_does_not_clear_a_local_hold_by_other(self):
        self.write_lease({"holder": "othermachine"})
        code, data, _ = self.run_check(alias="dune-sop-test.invalid")
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")
        self.assertEqual(code, 3)

    def test_unreachable_peer_refuses_acquire_without_override(self):
        code, _, _ = self.run_check("-Action", "AcquireLease", alias="dune-sop-test.invalid")
        self.assertEqual(code, 3)
        self.assertFalse(self.lease.exists())


class CrossMachineDocumentTests(unittest.TestCase):
    REQUIRED_SOP_HEADINGS = [
        "## 1. 主機環境與 SSH 配置",
        "## 2. 一次性初始化",
        "## 3. 每週例行切換",
        "## 3. 每週例行切換",
        "## 4. 異常處理及回滾",
        "## 5. Single Writer 與 Lease",
        "## 6. 來源主機離線時的獨立部署",
        "## 7. Smoke Test",
        "## 8. 待雙機連線驗證項目",
        "## 9. 本機實測紀錄",
    ]

    def test_sop_has_required_sections_and_not_run_marker(self):
        text = SOP.read_text(encoding="utf-8")
        for heading in self.REQUIRED_SOP_HEADINGS:
            self.assertIn(heading, text)
        self.assertIn("NOT RUN", text)

    def test_checklist_references_check_script_and_stops_on_blocked(self):
        text = CHECKLIST.read_text(encoding="utf-8")
        self.assertIn("tools/deploy/Invoke-CrossMachineCheck.ps1", text)
        self.assertIn("BLOCKED", text)
        self.assertIn("HH", text)

    def test_docs_contain_no_private_network_addresses_or_key_paths(self):
        # Hosts, tailnet addresses and key file paths stay in the operator's local notes.
        pattern = re.compile(r"\b100\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|id_[a-z0-9]+|codex_5060|\.ssh[\\/]")
        for path in (SOP, CHECKLIST):
            self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
