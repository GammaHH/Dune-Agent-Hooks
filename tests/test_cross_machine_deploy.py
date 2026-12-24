"""Regression for tools/deploy/Invoke-CrossMachineCheck.ps1 (read-only) and the cross-machine SOP documents.

Each test builds a throwaway Git repository and Dune home under a temporary directory, so the live
~/.dune-hooks, live Claude/Codex settings and any peer host are never touched. Remote behaviour is
driven by a fake `ssh` placed first on PATH; the real network is never used.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "deploy" / "Invoke-CrossMachineCheck.ps1"
SOP = ROOT / "CROSS-MACHINE-DEPLOYMENT-SOP.md"
CHECKLIST = ROOT / "CROSS-MACHINE-WEEKLY-CHECKLIST.md"
PREFLIGHT = ROOT / "RTX4050-FORMAL-DEPLOY-PREFLIGHT.md"
FAKE_CORE = "VERSION = '0.1.0'\nimport sys\nif '--version' in sys.argv:\n    print(VERSION)\n"
HEAD40 = "a" * 40
END = "---END---"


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
        self.project = base / "project"
        self.fakebin = base / "fakebin"
        self.fakebin.mkdir()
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
        self.project.mkdir()
        _git(self.project, "init", "-q", "-b", "main")
        (self.project / "README.md").write_text("fixture\n", encoding="utf-8")
        _git(self.project, "add", "-A")
        _git(self.project, "commit", "-q", "-m", "fixture")
        (self.home / "installation.json").write_text(json.dumps({
            "schemaVersion": 1, "agents": {},
            "claudeProjects": {str(self.project): {"core": str(release / "core.py")}}}), encoding="utf-8")
        self.lease = self.home / "deploy-lease.json"
        self.core_path = release / "core.py"
        self.env = os.environ.copy()
        self._fake_ssh(None)

    def tearDown(self):
        self._tmp.cleanup()

    def _fake_ssh(self, stdout, exit_code=0):
        """Install a fake ssh that prints `stdout` (None = no fake, ssh is not reachable)."""
        for name in ("ssh", "ssh.cmd"):
            (self.fakebin / name).unlink(missing_ok=True)
        if stdout is None:
            self.env["PATH"] = os.environ["PATH"]
            return
        posix = self.fakebin / "ssh"
        posix.write_text(f"#!/bin/sh\ncat <<'__FAKE__'\n{stdout}\n__FAKE__\nexit {exit_code}\n", encoding="utf-8")
        posix.chmod(0o755)
        (self.fakebin / "ssh.cmd").write_text(
            "@echo off\r\n" + "".join(f"echo {line}\r\n" for line in stdout.splitlines()) + f"exit /b {exit_code}\r\n",
            encoding="utf-8")
        self.env["PATH"] = str(self.fakebin) + os.pathsep + os.environ["PATH"]

    def run_check(self, *extra, alias=None):
        cmd = ["pwsh", "-NoProfile", "-File", str(SCRIPT), "-RepoRoot", str(self.repo),
               "-DuneHome", str(self.home), "-Machine", "testbox", "-Json"]
        if alias:
            cmd += ["-RemoteAlias", alias, "-RemoteTimeoutSeconds", "2"]
        cmd += list(extra)
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180, env=self.env)
        data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None
        return proc.returncode, data, proc.stderr

    def write_lease(self, payload):
        self.lease.write_text(json.dumps(payload), encoding="utf-8")

    # --- read-only facts -------------------------------------------------------------------

    def test_clean_fixture_reports_refs_and_intact_core(self):
        code, data, _ = self.run_check()
        self.assertNotEqual(code, 3)
        self.assertEqual(data["refs"]["worktreeDirty"], 0)
        self.assertEqual(data["refs"]["head"], data["refs"]["localMain"])
        self.assertEqual(data["refs"]["originMain"], "NOT FOUND (no fetch performed)")
        self.assertTrue(data["installed"][0]["intact"])
        self.assertTrue(data["installed"][0]["matchesMainCore"])
        self.assertEqual(data["smoke"]["exit"], 0)
        self.assertEqual(data["remote"]["state"], "NOT-CONFIGURED")

    def test_check_writes_nothing(self):
        before = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.run_check()
        after = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.assertEqual(before, after)
        self.assertFalse(self.lease.exists())

    def test_write_actions_are_not_offered(self):
        proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCRIPT), "-Action", "AcquireLease"],
                              capture_output=True, text=True, timeout=120, env=self.env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.lease.exists())

    def test_dirty_working_tree_is_drift(self):
        (self.repo / "untracked.txt").write_text("x", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertEqual(code, 2)
        self.assertTrue(any("worktree dirty" in d for d in data["drift"]))

    def test_local_main_behind_origin_main_is_drift(self):
        _git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        (self.repo / "more.txt").write_text("y", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "ahead")
        _git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        _git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        code, data, _ = self.run_check()
        self.assertTrue(any("local main differs from origin/main" in d for d in data["drift"]))
        self.assertNotEqual(data["refs"]["localMain"], data["refs"]["originMain"])

    def test_tampered_installed_core_is_not_executed(self):
        self.core_path.write_text(FAKE_CORE + "# tampered\n", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertFalse(data["installed"][0]["intact"])
        self.assertIsNone(data["smoke"])
        self.assertTrue(any("hash verification" in d for d in data["drift"]))
        self.assertEqual(code, 2)

    def test_head_not_on_local_main_is_drift(self):
        _git(self.repo, "checkout", "-q", "-b", "codex/side")
        (self.repo / "more.txt").write_text("y", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "side")
        _, data, _ = self.run_check()
        self.assertTrue(any("differs from local main" in d for d in data["drift"]))

    def test_deep_runs_compat_for_each_registered_project(self):
        shutil.copytree(ROOT / "src", self.repo / "src", dirs_exist_ok=True)
        _, data, _ = self.run_check("-Deep")
        self.assertEqual(len(data["deep"]), 1)
        entry = data["deep"][0]
        self.assertEqual(entry["exit"], 0)
        self.assertEqual(entry["writes"], "none")
        self.assertIs(entry["approvalGranted"], False)
        self.assertEqual(len(entry["installedCores"]), 1)

    # --- lease: read-only decisions --------------------------------------------------------

    def test_lease_held_by_other_blocks(self):
        self.write_lease({"holder": "othermachine"})
        code, data, _ = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")

    def test_unreadable_lease_blocks(self):
        self.lease.write_text("not json", encoding="utf-8")
        code, data, _ = self.run_check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["decision"], "UNREADABLE")

    def test_released_local_lease_without_peer_is_unverified_not_free(self):
        self.write_lease({"released": True, "releasedBy": "testbox"})
        code, data, _ = self.run_check()
        self.assertEqual(data["lease"]["local"], "RELEASED")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertNotEqual(code, 3)

    # --- peer: offline, incomplete, and complete responses ---------------------------------

    def test_unreachable_peer_is_not_run_and_not_presumed_released(self):
        self._fake_ssh(None)
        code, data, _ = self.run_check(alias="dune-sop-test.invalid")
        self.assertEqual(data["remote"]["state"], "UNREACHABLE")
        self.assertEqual(data["lease"]["remote"], "UNREACHABLE")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertNotEqual(code, 3)

    def test_unreachable_peer_does_not_clear_local_hold_by_other(self):
        self._fake_ssh(None)
        self.write_lease({"holder": "othermachine"})
        code, data, _ = self.run_check(alias="dune-sop-test.invalid")
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")
        self.assertEqual(code, 3)

    def test_weekly_wrapper_does_not_escalate_when_blocked(self):
        self.write_lease({"holder": "othermachine"})
        wrapper = ROOT / "tools" / "deploy" / "Invoke-WeeklySwitch.ps1"
        proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(wrapper), "-RepoRoot", str(self.repo),
                               "-DuneHome", str(self.home), "-Machine", "testbox", "-Json"],
                              capture_output=True, text=True, encoding="utf-8", timeout=180, env=self.env)
        self.assertEqual(proc.returncode, 3)
        data = json.loads(proc.stdout)
        self.assertFalse(data["escalated"])
        self.assertIsNone(data["deep"])
        self.assertEqual(data["writes"], "none")

    def test_weekly_wrapper_escalates_to_deep_on_drift_only(self):
        (self.repo / "untracked.txt").write_text("x", encoding="utf-8")
        wrapper = ROOT / "tools" / "deploy" / "Invoke-WeeklySwitch.ps1"
        proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(wrapper), "-RepoRoot", str(self.repo),
                               "-DuneHome", str(self.home), "-Machine", "testbox", "-Json"],
                              capture_output=True, text=True, encoding="utf-8", timeout=180, env=self.env)
        self.assertEqual(proc.returncode, 2)
        data = json.loads(proc.stdout)
        self.assertTrue(data["escalated"])
        self.assertIsNotNone(data["deep"])

    def test_truncated_peer_response_is_never_read_as_absent(self):
        # HEAD line only: no lease marker and no end marker.
        self._fake_ssh(HEAD40)
        code, data, _ = self.run_check(alias="fakehost")
        self.assertEqual(data["remote"]["state"], "INCOMPLETE")
        self.assertEqual(data["lease"]["remote"], "INCOMPLETE")
        self.assertNotEqual(data["lease"]["remote"], "ABSENT")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertIn("peer response incomplete (not read as ABSENT)", data["drift"])
        self.assertNotEqual(code, 3)

    def test_peer_lease_marker_without_end_marker_is_incomplete(self):
        self._fake_ssh("\n".join([HEAD40, "---LEASE---", "__ABSENT__"]))
        _, data, _ = self.run_check(alias="fakehost")
        self.assertEqual(data["lease"]["remote"], "INCOMPLETE")

    def test_peer_complete_absent_is_absent(self):
        self._fake_ssh("\n".join([HEAD40, "---LEASE---", "__ABSENT__", END]))
        _, data, _ = self.run_check(alias="fakehost")
        self.assertEqual(data["lease"]["remote"], "ABSENT")
        self.assertEqual(data["remote"]["head"], HEAD40)

    def test_peer_complete_holder_blocks(self):
        self._fake_ssh("\n".join([HEAD40, "---LEASE---", '{"holder": "desktop"}', END]))
        code, data, _ = self.run_check(alias="fakehost")
        self.assertEqual(data["lease"]["remote"], "HELD:desktop")
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")
        self.assertEqual(code, 3)

    def test_peer_empty_lease_body_is_incomplete_not_absent(self):
        self._fake_ssh("\n".join([HEAD40, "---LEASE---", END]))
        _, data, _ = self.run_check(alias="fakehost")
        self.assertEqual(data["lease"]["remote"], "INCOMPLETE")

    # --- input validation (reaches a remote shell) -----------------------------------------

    def test_alias_with_shell_metacharacters_is_usage_error(self):
        code, _, err = self.run_check(alias="x;rm")
        self.assertEqual(code, 4)
        self.assertIn("RemoteAlias", err)

    def test_remote_path_with_space_or_parent_is_usage_error(self):
        for bad in ("~/a b", "~/../etc"):
            code, _, err = self.run_check("-RemoteRepo", bad, alias="fakehost")
            self.assertEqual(code, 4, bad)
            self.assertIn("RemoteRepo", err)

    def test_remote_lease_path_with_command_substitution_is_usage_error(self):
        code, _, err = self.run_check("-RemoteLeasePath", "~/$(id)", alias="fakehost")
        self.assertEqual(code, 4)
        self.assertIn("RemoteLeasePath", err)


class CrossMachineDocumentTests(unittest.TestCase):
    REQUIRED_SOP_HEADINGS = [
        "## 1. 主機環境與 SSH 配置",
        "## 2. 一次性初始化",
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
        self.assertIn("tools/deploy/Invoke-WeeklySwitch.ps1", text)
        self.assertIn("BLOCKED", text)
        self.assertNotIn("AcquireLease", text)
        self.assertNotIn("ReleaseLease", text)

    def test_docs_contain_no_private_network_addresses_or_key_paths(self):
        pattern = re.compile(r"\b100\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|id_[a-z0-9]+|codex_5060|\.ssh[\\/]")
        for path in (SOP, CHECKLIST, PREFLIGHT):
            self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), path.name)

    def test_no_document_or_script_offers_lease_writes_or_overrides(self):
        for path in (SOP, CHECKLIST, PREFLIGHT, SCRIPT, ROOT / "tools" / "deploy" / "Invoke-WeeklySwitch.ps1"):
            text = path.read_text(encoding="utf-8")
            for word in ("AcquireLease", "ReleaseLease", "-Override", "AuthorizedBy"):
                self.assertNotIn(word, text, f"{word} in {path.name}")


if __name__ == "__main__":
    unittest.main()
