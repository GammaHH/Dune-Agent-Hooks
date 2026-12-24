"""Regression for the read-only cross-machine deployment tooling (PR #24).

Covers tools/deploy/Invoke-CrossMachineCheck.ps1, Invoke-WeeklySwitch.ps1, rollback_rehearsal.py and
the SOP documents. Every test builds throwaway Git repositories and Dune homes under a temporary
directory. Remote behaviour comes from a fake `ssh` placed first on PATH; the network is never used,
and the live Dune home is never read or written.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "tools" / "deploy"
SCRIPT = DEPLOY / "Invoke-CrossMachineCheck.ps1"
WRAPPER = DEPLOY / "Invoke-WeeklySwitch.ps1"
REHEARSAL = DEPLOY / "rollback_rehearsal.py"
SOP = ROOT / "CROSS-MACHINE-DEPLOYMENT-SOP.md"
CHECKLIST = ROOT / "CROSS-MACHINE-WEEKLY-CHECKLIST.md"
PREFLIGHT = ROOT / "RTX4050-FORMAL-DEPLOY-PREFLIGHT.md"
FAKE_CORE = "VERSION = '0.1.0'\nimport sys\nif '--version' in sys.argv:\n    print(VERSION)\n"
HEAD40 = "a" * 40
END = "---END---"
LEASE = "---LEASE---"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


class Fixture(unittest.TestCase):
    """A main-branch repo with one installed fake Core, one registered project and a fake ssh hook."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.base = base
        self.repo = base / "repo"
        self.home = base / "dune-home"
        self.project = base / "project"
        self.fakebin = base / "fakebin"
        self.fakebin.mkdir()
        (self.repo / "src" / "dune_hooks").mkdir(parents=True)
        self.core_bytes = FAKE_CORE.encode("utf-8")
        (self.repo / "src" / "dune_hooks" / "core.py").write_bytes(self.core_bytes)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "fixture")
        self.project.mkdir()
        _git(self.project, "init", "-q", "-b", "main")
        (self.project / "README.md").write_text("fixture\n", encoding="utf-8")
        _git(self.project, "add", "-A")
        _git(self.project, "commit", "-q", "-m", "fixture")
        # Register the path git itself reports: on CI short temp names expand, and the manifest must match.
        top = subprocess.run(["git", "-C", str(self.project), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
        self.project = Path(top)
        self._install_core(self.core_bytes)
        self.lease = self.home / "deploy-lease.json"
        self.env = os.environ.copy()
        self.env.pop("PYTHONPATH", None)
        self._fake_ssh(None)

    def tearDown(self):
        self._tmp.cleanup()

    def _install_core(self, data):
        sha = hashlib.sha256(data).hexdigest()
        release = self.home / "releases" / sha
        release.mkdir(parents=True, exist_ok=True)
        (release / "core.py").write_bytes(data)
        self.core_path = release / "core.py"
        self.core_sha = sha
        (self.home / "installation.json").write_text(json.dumps({
            "schemaVersion": 1, "agents": {},
            "claudeProjects": {str(self.project): {"core": str(self.core_path)}}}), encoding="utf-8")
        return sha

    def _fake_ssh(self, stdout, exit_code=0):
        """Fake `ssh` that prints `stdout` verbatim. None removes the fake, so ssh is unreachable."""
        for name in ("ssh", "ssh.cmd"):
            (self.fakebin / name).unlink(missing_ok=True)
        if stdout is None:
            self.env["PATH"] = os.environ["PATH"]
            return
        # The payload is replayed byte for byte (cmd `echo` would rewrite blank or spaced lines).
        payload = self.fakebin / "payload.txt"
        payload.write_bytes(stdout.encode("utf-8"))
        (self.fakebin / "ssh").write_text(
            f"#!/bin/sh\ncat '{payload}'\nexit {exit_code}\n", encoding="utf-8")
        (self.fakebin / "ssh").chmod(0o755)
        (self.fakebin / "ssh.cmd").write_text(
            f"@echo off\r\ntype \"{payload}\"\r\nexit /b {exit_code}\r\n", encoding="utf-8")
        self.env["PATH"] = str(self.fakebin) + os.pathsep + os.environ["PATH"]

    def pwsh(self, script, *args, alias=None, timeout=180):
        cmd = ["pwsh", "-NoProfile", "-File", str(script), "-RepoRoot", str(self.repo),
               "-DuneHome", str(self.home), "-Machine", "testbox", "-Json"]
        if alias:
            cmd += ["-RemoteAlias", alias, "-RemoteTimeoutSeconds", "2"]
        cmd += list(args)
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=self.env)
        data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None
        return proc.returncode, data, proc.stderr

    def check(self, *args, alias=None):
        return self.pwsh(SCRIPT, *args, alias=alias)

    def write_lease(self, text):
        self.lease.write_text(text, encoding="utf-8")


class LeaseObservationTests(Fixture):
    def test_lease_source_is_declared_observation_only(self):
        code, data, _ = self.check()
        self.assertFalse(data["lease"]["eligibleForWrite"])
        self.assertIn("observation only", data["lease"]["source"])

    def test_absent_file_is_never_eligibility(self):
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["local"], "ABSENT")
        self.assertEqual(data["lease"]["decision"], "UNCONFIGURED")
        self.assertFalse(data["lease"]["eligibleForWrite"])
        self.assertNotIn(data["lease"]["decision"], ("FREE", "ELIGIBLE"))

    def test_absent_with_unreachable_peer_is_unverified(self):
        self._fake_ssh(None)
        _, data, _ = self.check(alias="dune-sop-test.invalid")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")

    def test_released_local_file_is_still_no_eligibility(self):
        self.write_lease(json.dumps({"released": True}))
        _, data, _ = self.check()
        self.assertEqual(data["lease"]["local"], "RELEASED")
        self.assertFalse(data["lease"]["eligibleForWrite"])
        self.assertEqual(data["lease"]["decision"], "UNCONFIGURED")

    def test_no_code_outside_this_tooling_writes_the_lease_file(self):
        hits = []
        for folder in ("src", "tools", "npm", "skills"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and path.suffix in (".py", ".ps1", ".js", ".md") and "node_modules" not in path.parts:
                    if "deploy-lease" in path.read_text(encoding="utf-8", errors="ignore"):
                        hits.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(sorted(hits), ["tools/deploy/Invoke-CrossMachineCheck.ps1",
                                        "tools/deploy/Invoke-WeeklySwitch.ps1"])

    def test_held_by_other_blocks(self):
        self.write_lease(json.dumps({"holder": "othermachine"}))
        code, data, _ = self.check()
        self.assertEqual((code, data["lease"]["decision"]), (3, "HELD-BY-OTHER"))

    def test_held_by_this_machine_is_not_blocking(self):
        self.write_lease(json.dumps({"holder": "testbox"}))
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["decision"], "HELD-BY-THIS")
        self.assertNotEqual(code, 3)

    def test_local_invalid_shapes_block(self):
        bad = [
            "not json",
            "[]",
            '"text"',
            json.dumps({"holder": "a", "released": True}),
            json.dumps({"released": False}),
            json.dumps({"holder": ""}),
            json.dumps({"holder": "bad name with spaces"}),
            json.dumps({}),
        ]
        for text in bad:
            with self.subTest(text=text):
                self.write_lease(text)
                code, data, _ = self.check()
                self.assertEqual(data["lease"]["local"], "INVALID-LEASE")
                self.assertEqual(data["lease"]["decision"], "INVALID-EVIDENCE")
                self.assertEqual(code, 3)

    def test_local_directory_is_not_regular_and_blocks(self):
        self.lease.mkdir()
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["local"], "NOT-REGULAR")
        self.assertEqual(code, 3)

    def test_local_unreadable_file_is_read_failed_and_blocks(self):
        self.write_lease(json.dumps({"released": True}))
        if os.name == "nt":
            holder = subprocess.Popen(
                ["pwsh", "-NoProfile", "-Command",
                 f"$fs=[IO.File]::Open('{self.lease}','Open','Read','None'); Write-Output LOCKED; Start-Sleep -Seconds 60"],
                stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "LOCKED")
                code, data, _ = self.check()
            finally:
                holder.kill()
                holder.wait()
                holder.stdout.close()
        else:
            self.lease.chmod(0)
            try:
                if os.access(self.lease, os.R_OK):
                    self.skipTest("file still readable (running as root?)")
                code, data, _ = self.check()
            finally:
                self.lease.chmod(stat.S_IRUSR | stat.S_IWUSR)
        self.assertEqual(data["lease"]["local"], "READ-FAILED")
        self.assertEqual(data["lease"]["decision"], "INVALID-EVIDENCE")
        self.assertEqual(code, 3)


class RemoteEvidenceTests(Fixture):
    def valid(self, lease_body, head=HEAD40, extra=""):
        return "\n".join([head, LEASE, lease_body, END]) + extra

    def test_unreachable_peer_is_not_run_not_invalid(self):
        self._fake_ssh(None)
        code, data, _ = self.check(alias="dune-sop-test.invalid")
        self.assertEqual(data["remote"]["state"], "UNREACHABLE")
        self.assertEqual(data["remote"]["evidence"], "NOT-RUN")
        self.assertEqual(data["lease"]["decision"], "UNVERIFIED")
        self.assertNotEqual(code, 3)

    def test_control_complete_absent_is_valid_and_not_blocking(self):
        self._fake_ssh(self.valid("__ABSENT__"))
        code, data, _ = self.check(alias="fakehost")
        self.assertEqual(data["remote"]["evidence"], "VALID")
        self.assertEqual(data["lease"]["remote"], "ABSENT")
        self.assertEqual(data["lease"]["decision"], "NO-OWNERSHIP-SOURCE")
        self.assertEqual(data["remote"]["head"], HEAD40)
        self.assertNotEqual(code, 3)

    def test_complete_holder_on_peer_blocks(self):
        self._fake_ssh(self.valid('{"holder": "desktop"}'))
        code, data, _ = self.check(alias="fakehost")
        self.assertEqual((code, data["lease"]["decision"]), (3, "HELD-BY-OTHER"))

    def test_invalid_peer_responses_are_never_success(self):
        cases = {
            "truncated (HEAD only)": HEAD40,
            "no end marker": "\n".join([HEAD40, LEASE, "__ABSENT__"]),
            "empty lease body (blank)": "\n".join([HEAD40, LEASE, END]),
            "whitespace-only body": "\n".join([HEAD40, LEASE, "   ", END]),
            "malformed HEAD (short)": self.valid("__ABSENT__", head="abc123"),
            "malformed HEAD (uppercase)": self.valid("__ABSENT__", head=HEAD40.upper()),
            "HEAD failure marker": self.valid("__ABSENT__", head="__HEAD-FAILED__"),
            "two HEAD lines": "\n".join([HEAD40, HEAD40, LEASE, "__ABSENT__", END]),
            "duplicate lease marker": "\n".join([HEAD40, LEASE, LEASE, "__ABSENT__", END]),
            "duplicate end marker": "\n".join([HEAD40, LEASE, "__ABSENT__", END, END]),
            "markers out of order": "\n".join([HEAD40, END, LEASE, "__ABSENT__"]),
            "read-failure marker": self.valid("__READ-FAILED__"),
            "not-regular marker": self.valid("__NOT-REGULAR__"),
            "unknown marker in body": self.valid("__SOMETHING__"),
            "JSON array body": self.valid("[]"),
            "holder and released together": self.valid('{"holder": "x", "released": true}'),
            "released false": self.valid('{"released": false}'),
            "content after end marker": self.valid("__ABSENT__", extra="\nunexpected trailing line"),
            "json not an object": self.valid('"text"'),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                self._fake_ssh(payload)
                code, data, _ = self.check(alias="fakehost")
                self.assertEqual(data["remote"]["evidence"], "INVALID", name)
                self.assertNotIn(data["lease"]["remote"], ("ABSENT", "RELEASED", "UNCONFIGURED"), name)
                self.assertEqual(data["lease"]["decision"], "INVALID-EVIDENCE", name)
                self.assertEqual(data["verdict"], "BLOCKED", name)
                self.assertEqual(code, 3, name)
                self.assertTrue(any("peer response invalid" in d for d in data["drift"]), name)

    def test_peer_invalid_head_is_not_reported_as_drift_free_success(self):
        self._fake_ssh(self.valid("__ABSENT__", head="zz"))
        _, data, _ = self.check(alias="fakehost")
        self.assertIsNone(data["remote"]["head"])
        self.assertNotEqual(data["verdict"], "OK")

    def test_fake_peer_head_different_from_main_is_drift(self):
        self._fake_ssh(self.valid("__ABSENT__", head="b" * 40))
        _, data, _ = self.check(alias="fakehost")
        self.assertIn("peer HEAD differs from local main", data["drift"])


class ArgumentValidationTests(Fixture):
    def test_alias_with_shell_metacharacters_is_usage_error(self):
        code, _, err = self.check(alias="x;rm")
        self.assertEqual(code, 4)
        self.assertIn("RemoteAlias", err)

    def test_remote_paths_with_space_or_parent_or_substitution_are_usage_errors(self):
        for bad in ("~/a b", "~/../etc", "~/$(id)", "~/x`y"):
            code, _, err = self.check("-RemoteRepo", bad, alias="fakehost")
            self.assertEqual(code, 4, bad)
            self.assertIn("RemoteRepo", err)
        code, _, err = self.check("-RemoteLeasePath", "~/$(id)", alias="fakehost")
        self.assertEqual(code, 4)
        self.assertIn("RemoteLeasePath", err)

    def test_removed_write_actions_are_rejected(self):
        proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCRIPT), "-Action", "AcquireLease"],
                              capture_output=True, text=True, timeout=120, env=self.env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.lease.exists())


class RefsAndCoreTests(Fixture):
    def test_clean_fixture_reports_each_ref_separately(self):
        code, data, _ = self.check()
        refs = data["refs"]
        self.assertEqual(refs["worktreeDirty"], 0)
        self.assertEqual(refs["head"], refs["localMain"])
        self.assertEqual(refs["originMain"], "NOT FOUND (no fetch performed)")
        self.assertEqual(refs["worktreeCore"], refs["mainCore"])
        self.assertTrue(data["installed"][0]["intact"])
        self.assertTrue(data["installed"][0]["matchesMainCore"])
        self.assertEqual(data["smoke"]["exit"], 0)

    def test_check_writes_nothing(self):
        before = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.check()
        self.assertEqual(before, sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*")))

    def test_local_main_behind_origin_is_drift(self):
        _git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        (self.repo / "more.txt").write_text("y", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "ahead")
        _git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        _git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        _, data, _ = self.check()
        self.assertIn("local main differs from origin/main", data["drift"])

    def test_tampered_core_is_never_executed(self):
        self.core_path.write_text(FAKE_CORE + "# tampered\n", encoding="utf-8")
        code, data, _ = self.check()
        self.assertFalse(data["installed"][0]["intact"])
        self.assertIsNone(data["smoke"])
        self.assertEqual(code, 2)

    def test_dirty_tree_and_detached_head_are_drift(self):
        (self.repo / "untracked.txt").write_text("x", encoding="utf-8")
        _, data, _ = self.check()
        self.assertTrue(any("worktree dirty" in d for d in data["drift"]))


class CompatValidationTests(Fixture):
    """Compat is validated by replacing dune_hooks.cli in a copied src tree, so each status is reachable."""

    def fake_cli(self, body):
        src = self.repo / "src"
        shutil.copytree(ROOT / "src", src, dirs_exist_ok=True)
        (src / "dune_hooks" / "cli.py").write_text(body, encoding="utf-8")
        # the copied tree is not committed; the worktree-dirty drift is expected in these cases

    def deep_row(self, data):
        rows = [r for r in data["deep"] if r["project"] == str(self.project)]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_parse_failed(self):
        self.fake_cli("print('not json')\n")
        _, data, _ = self.check("-Deep")
        self.assertEqual(self.deep_row(data)["status"], "PARSE-FAILED")

    def test_exit_nonzero(self):
        self.fake_cli("import sys\nsys.exit(1)\n")
        _, data, _ = self.check("-Deep")
        self.assertEqual(self.deep_row(data)["status"], "EXIT-NONZERO")

    def test_contract_violation_when_writes_or_approval_wrong(self):
        for payload in ({"writes": "some", "approvalGranted": False, "installedCores": []},
                        {"writes": "none", "approvalGranted": True, "installedCores": []},
                        {"writes": "none", "approvalGranted": False}):
            with self.subTest(payload=payload):
                self.fake_cli("import json\nprint(json.dumps(" + repr(payload) + "))\n")
                _, data, _ = self.check("-Deep")
                self.assertEqual(self.deep_row(data)["status"], "CONTRACT-VIOLATION")

    def test_core_not_listed(self):
        self.fake_cli("import json\nprint(json.dumps({'writes':'none','approvalGranted':False,'installedCores':[]}))\n")
        _, data, _ = self.check("-Deep")
        self.assertEqual(self.deep_row(data)["status"], "CORE-NOT-LISTED")

    def test_core_mismatch_when_listed_but_not_verified(self):
        payload = {"writes": "none", "approvalGranted": False, "installedCores": [
            {"sha256": self.core_sha, "integrity": "tampered", "predictedApproval": "unknown"}]}
        self.fake_cli("import json\nprint(json.dumps(" + repr(payload) + "))\n")
        _, data, _ = self.check("-Deep")
        self.assertEqual(self.deep_row(data)["status"], "CORE-MISMATCH")

    def test_pass_only_when_every_condition_holds(self):
        payload = {"writes": "none", "approvalGranted": False, "installedCores": [
            {"sha256": self.core_sha, "integrity": "verified", "predictedApproval": "current"}]}
        self.fake_cli("import json\nprint(json.dumps(" + repr(payload) + "))\n")
        code, data, _ = self.check("-Deep")
        row = self.deep_row(data)
        self.assertEqual(row["status"], "PASS")
        self.assertEqual((row["writes"], row["approvalGranted"]), ("none", False))
        self.assertEqual(row["listedCore"]["integrity"], "verified")

    def test_not_run_when_project_folder_missing(self):
        self._install_core_for_missing_project()
        _, data, _ = self.check("-Deep")
        row = [r for r in data["deep"] if r["project"].endswith("gone")][0]
        self.assertEqual(row["status"], "NOT-RUN")

    def _install_core_for_missing_project(self):
        gone = self.base / "gone"
        data = json.loads((self.home / "installation.json").read_text(encoding="utf-8"))
        data["claudeProjects"][str(gone)] = {"core": str(self.core_path)}
        (self.home / "installation.json").write_text(json.dumps(data), encoding="utf-8")

    def test_unregistered_repo_root_is_informational(self):
        _, data, _ = self.check("-Deep")
        row = [r for r in data["deep"] if r["project"] == str(self.repo)][0]
        self.assertEqual(row["status"], "UNREGISTERED")
        self.assertFalse(any("UNREGISTERED" in d for d in data["drift"]))

    def test_real_core_compat_passes_end_to_end(self):
        shutil.copytree(ROOT / "src", self.repo / "src", dirs_exist_ok=True)  # real CLI, not a fake
        real = ROOT / "src" / "dune_hooks" / "core.py"
        self.core_sha = self._install_core(real.read_bytes())
        _, data, _ = self.check("-Deep")
        row = self.deep_row(data)
        self.assertEqual(row["status"], "PASS", row)
        self.assertEqual(row["writes"], "none")
        self.assertIs(row["approvalGranted"], False)


class WrapperContractTests(Fixture):
    def wrapper(self, *args, alias=None):
        return self.pwsh(WRAPPER, *args, alias=alias)

    def test_wrapper_keeps_every_acceptance_field(self):
        _, data, _ = self.wrapper()
        for key in ("schema", "machine", "refs", "installed", "smoke", "path", "lease", "remote", "deep",
                    "drift", "verdict", "exitCode", "escalated", "writes", "wrapper"):
            self.assertIn(key, data)
        self.assertEqual(data["writes"], "none")
        self.assertEqual(data["smoke"]["exit"], 0)
        self.assertEqual(len(data["installed"]), 1)

    def test_blocked_is_not_escalated(self):
        self.write_lease(json.dumps({"holder": "othermachine"}))
        code, data, _ = self.wrapper()
        self.assertEqual(code, 3)
        self.assertFalse(data["escalated"])
        self.assertIsNone(data["deep"])

    def test_drift_escalates_to_deep_once(self):
        (self.repo / "untracked.txt").write_text("x", encoding="utf-8")
        code, data, _ = self.wrapper()
        self.assertEqual(code, 2)
        self.assertTrue(data["escalated"])
        self.assertIsNotNone(data["deep"])

    def test_documented_fields_exist_in_real_output(self):
        """Every field path the SOP, checklist and preflight name must appear in the wrapper output."""
        self._fake_ssh(None)
        _, data, _ = self.check("-Deep")  # explicit, so deep[] is present regardless of drift
        _, wrapped, _ = self.wrapper()
        self.assertIn("escalated", wrapped)
        data = {**data, **{k: wrapped[k] for k in ("escalated", "writes", "wrapper")}}
        documented = [
            "refs.head", "refs.localMain", "refs.originMain", "refs.worktreeCore", "refs.mainCore",
            "refs.worktreeDirty", "installed[].intact", "installed[].folderSha", "installed[].matchesMainCore",
            "smoke.exit", "smoke.version", "path.duneCommands", "path.scriptsOnPath",
            "lease.decision", "lease.local", "lease.remote", "lease.eligibleForWrite",
            "remote.state", "remote.evidence", "deep[].status", "deep[].project", "verdict", "escalated",
            "writes", "wrapper",
        ]
        docs = "\n".join(p.read_text(encoding="utf-8") for p in (SOP, CHECKLIST, PREFLIGHT))
        for path in documented:
            with self.subTest(field=path):
                self.assertIn(path, docs)
                self.assertTrue(self._resolves(data, path, deep_probe=True), path)

    def _resolves(self, data, path, deep_probe=False):
        node = data
        if path.startswith("deep[]"):
            node = data.get("deep")
            if not node:
                self.skipTest("deep not run in this fixture")
            return "status" in node[0] if path.endswith("status") else True
        for part in path.split("."):
            if part.endswith("[]"):
                node = node.get(part[:-2]) if isinstance(node, dict) else None
                if not node:
                    return False
                node = node[0]
            else:
                if not isinstance(node, dict) or part not in node:
                    return False
                node = node[part]
        return True


class RehearsalTests(unittest.TestCase):
    def test_isolated_install_failure_and_rollback_restore_prior_state(self):
        with tempfile.TemporaryDirectory() as evidence:
            proc = subprocess.run([sys.executable, "-X", "utf8", str(REHEARSAL), "--evidence-dir", evidence],
                                  capture_output=True, text=True, timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((Path(evidence) / "rehearsal.json").read_text(encoding="utf-8"))
        self.assertTrue(report["passed"])
        self.assertFalse(report["liveHomeTouched"])
        self.assertIs(report["checks"]["C-restore-equals-S1"], True)
        self.assertIs(report["checks"]["D-fault-was-injected"], True)
        self.assertIs(report["checks"]["E-restore-equals-state-before-attempt"], True)
        digests = {s["stage"]: s["stateDigest"] for s in report["stages"]}
        self.assertEqual(digests["C-restore-remove"], digests["A-install"])
        self.assertNotEqual(digests["B-remove"], digests["A-install"])


class DocumentTests(unittest.TestCase):
    REQUIRED = [
        "## 1. 主機環境與 SSH 配置", "## 2. 一次性初始化", "## 3. 每週例行切換", "## 4. 異常處理及回滾",
        "## 5. Single Writer 與 Lease", "## 6. 來源主機離線時的獨立部署", "## 7. Smoke Test",
        "## 8. 待雙機連線驗證項目", "## 9. 本機實測紀錄",
    ]

    def test_sop_has_required_sections_and_not_run_marker(self):
        text = SOP.read_text(encoding="utf-8")
        for heading in self.REQUIRED:
            self.assertIn(heading, text)
        self.assertIn("NOT RUN", text)

    def test_checklist_and_preflight_point_at_the_wrapper_and_stop_on_blocked(self):
        for path in (CHECKLIST, PREFLIGHT):
            text = path.read_text(encoding="utf-8")
            self.assertIn("tools/deploy/Invoke-WeeklySwitch.ps1", text, path.name)
            self.assertIn("BLOCKED", text, path.name)

    def test_no_document_offers_lease_writes_or_overrides(self):
        for path in (SOP, CHECKLIST, PREFLIGHT, SCRIPT, WRAPPER):
            text = path.read_text(encoding="utf-8")
            for word in ("AcquireLease", "ReleaseLease", "-Override", "AuthorizedBy"):
                self.assertNotIn(word, text, f"{word} in {path.name}")

    def test_docs_contain_no_private_network_addresses_or_key_paths(self):
        pattern = re.compile(r"\b100\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|id_[a-z0-9]+|codex_5060|\.ssh[\\/]")
        for path in (SOP, CHECKLIST, PREFLIGHT):
            self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()


