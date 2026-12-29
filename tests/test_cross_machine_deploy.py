"""Regression for the read-only cross-machine deployment tooling (PR #24, remediation round 2).

Covers tools/deploy/Invoke-CrossMachineCheck.ps1, Invoke-WeeklySwitch.ps1, rollback_rehearsal.py and the SOP documents.

PowerShell tests run only on Windows with PowerShell 7 (the tooling declares Windows-only, SOP section 0). Each test builds
throwaway repositories, a real installed Dune Core (from this checkout's src/) and an isolated Dune home under a temporary
directory. The peer is a fake ssh (tests/fixtures_cross_machine/fake_ssh.py) passed through the explicit
-SshExecutable / -SshPrefixArguments seam; no network is used and the live Dune home is never read or written.
"""

import hashlib
import importlib.util
from unittest import mock
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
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
FAKE_SSH = Path(__file__).resolve().parent / "fixtures_cross_machine" / "fake_ssh.py"
TARGET_MAIN = "f1a3212d742dfd9e14a01d9af1bb4f695f5f0a85"

IS_WINDOWS_PS = sys.platform == "win32" and shutil.which("pwsh") is not None
NEEDS_WINDOWS = unittest.skipUnless(IS_WINDOWS_PS, "PowerShell 7 on Windows is required (SOP section 0)")


def git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def run_core(src, code, *args):
    """Run Python with -I -B against a given src folder; the Core under test is imported from there."""
    script = "import sys, json; from pathlib import Path; sys.path.insert(0, sys.argv[1]); " + code
    proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(src), *args],
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return proc.stdout


class Fixture(unittest.TestCase):
    """main = a copy of this checkout's src/ (real Core, real compat); one installed Core; one registered project."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.base = base
        self.repo = base / "repo"
        self.home = base / "dune-home"
        self.claude = base / "claude"
        self.project = base / "project"
        self.fakebin = base / "fakebin"
        self.fakebin.mkdir()
        self.calls = self.fakebin / "calls.txt"
        self.ssh_config = self.fakebin / "fake_ssh.json"
        shutil.copytree(ROOT / "src", self.repo / "src", ignore=shutil.ignore_patterns("__pycache__"))
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "fixture src")
        self.main_head = git(self.repo, "rev-parse", "HEAD")
        self._make_project()
        self._install()
        self.set_ssh(self.valid())

    def tearDown(self):
        self._tmp.cleanup()

    # --- fixture construction
    def _make_project(self):
        self.project.mkdir()
        git(self.project, "init", "-q", "-b", "main")
        (self.project / ".gitignore").write_text(".claude/settings.local.json\n", encoding="utf-8")
        (self.project / "README.md").write_text("fixture\n", encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", "fixture")
        head = git(self.project, "rev-parse", "HEAD")
        (self.project / ".dune-hook.json").write_text(json.dumps({"schemaVersion": 1, "rules": {"comments": {
            "base": head, "include": ["*.py"]}}}), encoding="utf-8")
        self.project = Path(git(self.project, "rev-parse", "--show-toplevel")).resolve()

    def _install(self):
        run_core(self.repo / "src", (
            "from dune_hooks import core; "
            "core.install(Path(sys.argv[2]), 'install', claude_home=Path(sys.argv[3]), claude_projects=[Path(sys.argv[4])], "
            "native_review_confirmed=True)"), str(self.home), str(self.claude), str(self.project))
        self.core_path = self.home / "releases" / sha256_bytes((self.repo / "src" / "dune_hooks" / "core.py").read_bytes()) / "core.py"

    def approve(self):
        adapter = sha256_bytes((self.project / ".dune-hook.json").read_bytes())
        run_core(self.repo / "src", (
            "from dune_hooks import core; "
            "core.approve(Path(sys.argv[2]), Path(sys.argv[3]), 'claude', sys.argv[4], None)"),
            str(self.home), str(self.project), adapter)

    # --- fake peer
    def valid(self, head=None, lease="__ABSENT__"):
        """head=None means the real main HEAD; any other value (including "") is sent as given."""
        value = self.main_head if head is None else head
        return f"{value}\n---LEASE---\n{lease}\n---END---\n"

    def set_ssh(self, *modes):
        """Each call to the fake ssh uses the next mode; the last one repeats. A mode is a dict:
        stdout, stderr, exit, sleep (seconds), mutate ({path, text}) applied before the reply."""
        normal = [{"stdout": m} if isinstance(m, str) else m for m in modes]
        self.ssh_config.write_text(json.dumps({"modes": normal}), encoding="utf-8")
        if self.calls.exists():
            self.calls.unlink()

    def ssh_calls(self):
        return int(self.calls.read_text()) if self.calls.exists() else 0

    # --- running the check
    def pwsh(self, script, *args, alias="testbox", timeout=300):
        repo = [] if "-RepoRoot" in args else ["-RepoRoot", str(self.repo)]
        cmd = ["pwsh", "-NoProfile", "-File", str(script), *repo, "-DuneHome", str(self.home),
               "-Machine", "testbox", "-Json", "-ProbeTimeoutSeconds", "60"]
        if alias:
            cmd += ["-RemoteAlias", alias, "-RemoteTimeoutSeconds", "2",
                    "-SshExecutable", sys.executable, "-SshPrefixArguments", str(FAKE_SSH)]
        cmd += list(args)
        env = {**os.environ, "FAKE_SSH_STATE": str(self.fakebin)}
        env.pop("PYTHONPATH", None)
        env.update(getattr(self, "env_extra", {}))
        if getattr(self, "path_env", None) is not None:
            key = next((k for k in env if k.upper() == "PATH"), "PATH")
            env[key] = self.path_env
        started = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env,
                              cwd=getattr(self, "cwd", None))
        elapsed = time.monotonic() - started
        data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None
        return proc.returncode, data, proc.stderr, elapsed

    def check(self, *args, alias="testbox"):
        code, data, err, _ = self.pwsh(SCRIPT, *args, alias=alias)
        return code, data, err

    def wrapper(self, *args, alias="testbox"):
        code, data, err, _ = self.pwsh(WRAPPER, *args, alias=alias)
        return code, data, err

    def healthy(self):
        """A machine with no drift: origin/main exists and dune is in the user Scripts directory, the only dune on PATH.
        APPDATA is redirected into the fixture so the Scripts directory is inside it."""
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        appdata = self.base / "appdata"
        appdata.mkdir()
        self.env_extra = {"APPDATA": str(appdata)}
        where = subprocess.run(
            [sys.executable, "-c", "import os,sysconfig;print(sysconfig.get_path('scripts', os.name+'_user'))"],
            capture_output=True, text=True, env={**os.environ, **self.env_extra}).stdout.strip()
        self.scripts = Path(where)
        self.scripts.mkdir(parents=True, exist_ok=True)
        (self.scripts / "dune.cmd").write_text("@exit /b 0\r\n", encoding="utf-8")
        # A developer may already have a real Dune on PATH. Keep only the
        # fixture launcher plus tool directories without a Dune application.
        self.tool_paths = [folder for folder in os.get_exec_path() if os.path.isabs(folder)
                           and not any((Path(folder) / ('dune' + ext)).is_file()
                                       for ext in ('', '.com', '.exe', '.cmd', '.bat'))]
        self.path_env = os.pathsep.join([str(self.scripts), *self.tool_paths])
        return self.scripts


@NEEDS_WINDOWS
class ArgumentValidationTests(Fixture):
    def test_alias_with_shell_metacharacters_is_usage_error(self):
        code, _, _ = self.check(alias="test;box")
        self.assertEqual(code, 4)

    def test_alias_with_trailing_newline_is_rejected_not_accepted(self):
        # R-06: .NET '$' also matches before a trailing newline; the script must use \z.
        code, _, _ = self.check(alias="testbox\n")
        self.assertEqual(code, 4)

    def test_remote_paths_with_space_parent_or_substitution_are_usage_errors(self):
        for name, value in (("RemoteRepo", "~/Dune Agent"), ("RemoteRepo", "~/../etc"), ("RemoteLeasePath", "~/$(id)")):
            code, _, _ = self.check("-" + name, value)
            self.assertEqual(code, 4, f"{name}={value!r}")

    def test_removed_write_actions_are_rejected_by_the_parameter_binder(self):
        for flag in ("-AcquireLease", "-ReleaseLease", "-Override"):
            proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCRIPT), flag], capture_output=True, text=True)
            self.assertNotIn(proc.returncode, (0, 2, 3), flag)


@NEEDS_WINDOWS
class LeaseObservationTests(Fixture):
    def test_lease_source_is_declared_observation_only_and_never_eligible(self):
        code, data, _ = self.check()
        self.assertFalse(data["lease"]["eligibleForWrite"])
        self.assertIn("observation only", data["lease"]["source"])

    def test_absent_local_lease_with_peer_absent_is_not_eligibility(self):
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["local"], "ABSENT")
        self.assertFalse(data["lease"]["eligibleForWrite"])

    def test_held_by_other_on_peer_blocks(self):
        self.set_ssh(self.valid(lease='{"holder": "other-host"}'))
        code, data, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["decision"], "HELD-BY-OTHER")

    def test_held_by_this_machine_is_drift_not_a_silent_pass(self):
        self.set_ssh(self.valid(lease='{"holder": "testbox"}'))
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["decision"], "HELD-BY-THIS")
        self.assertEqual(code, 2)
        self.assertTrue(any("HH must confirm" in d for d in data["drift"]))

    def test_holder_and_released_together_is_invalid_and_blocks(self):
        self.set_ssh(self.valid(lease='{"holder": "a", "released": true}'))
        code, data, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["decision"], "INVALID-EVIDENCE")

    def test_local_lease_directory_is_not_regular_and_blocks(self):
        lease = self.home / "deploy-lease.json"
        lease.mkdir()
        code, data, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["local"], "NOT-REGULAR")

    def test_lease_written_as_a_one_element_array_is_invalid_not_released(self):
        # L-01: PowerShell would unroll [{"released": true}] into the object; the array form is never a lease.
        (self.home / "deploy-lease.json").write_text('[{"released": true}]', encoding="utf-8")
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["local"], "INVALID-LEASE")
        self.assertEqual(code, 3)

    def test_local_lease_with_non_json_is_invalid_and_blocks(self):
        (self.home / "deploy-lease.json").write_text("not json", encoding="utf-8")
        code, data, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(data["lease"]["local"], "INVALID-LEASE")


@NEEDS_WINDOWS
class RemoteEvidenceTests(Fixture):
    def test_complete_valid_peer_response_is_valid_evidence(self):
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "VALID")
        self.assertEqual(data["remote"]["head"], self.main_head)
        self.assertEqual(data["lease"]["remote"], "ABSENT")

    def test_blank_head_is_checked_and_invalid_not_skipped(self):
        # R-01: an empty HEAD line must not pass just because the value is blank.
        self.set_ssh(self.valid(head=""))
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "INVALID")
        self.assertEqual(code, 3)

    def test_ssh_contract_and_real_lease_command(self):
        code, data, _ = self.check("-RemoteRepo", "repo", "-RemoteLeasePath", "peer/lease")
        self.assertEqual(data["remote"]["evidence"], "VALID")
        args = json.loads((self.fakebin / "arguments.json").read_text())
        options = [args[i+1] for i, part in enumerate(args) if part == "-o"]
        for item in ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                     "ControlMaster=no", "ControlPath=none", "ForwardAgent=no", "PermitLocalCommand=no"):
            self.assertIn(item, options)
        command = args[-1]
        self.assertIn('elif [ -L "$p" ]', command)
        git_dir = Path(shutil.which("git.exe")).resolve()
        shell = next((root / "usr/bin/sh.exe" for root in git_dir.parents
                      if (root / "usr/bin/sh.exe").is_file()), git_dir.parent / "sh.exe")
        self.assertTrue(shell.is_file(), "Git for Windows bin/sh.exe required")

        def reply():
            # Minimal Git for Windows includes usr/bin but not the bin wrapper.
            builtins = "hash -p /usr/bin/dirname.exe dirname; hash -p /usr/bin/cat.exe cat; "
            return subprocess.run([str(shell), "-c", builtins + command], cwd=self.base, timeout=15,
                                  capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertIn("__DIR-UNAVAILABLE__", reply())
        peer = self.base / "peer"
        peer.mkdir()
        self.assertIn("__ABSENT__", reply())
        lease = peer / "lease"
        lease.write_text('{"released":true}', encoding="ascii")
        self.assertEqual(reply(), [self.main_head, "---LEASE---", '{"released":true}', "---END---"])
        lease.unlink()
        lease.mkdir()
        self.assertIn("__NOT-REGULAR__", reply())

    def test_measured_roots_detect_writes(self):
        profile = self.base / "profile"
        self.env_extra = {"USERPROFILE": str(profile)}
        for target, label in [(self.home / "new", "dune-home"), (self.repo / "new", "repo"),
                              (profile / ".ssh/known_hosts", "known_hosts"),
                              (profile / ".codex/hooks.json", "hooks.json"),
                              (self.project / "CLAUDE.md", "CLAUDE.md")]:
            target.parent.mkdir(parents=True, exist_ok=True)
            self.set_ssh({"stdout": self.valid(), "mutate": {"path": str(target), "text": "changed"}})
            code, data, _ = self.check()
            self.assertEqual(code, 3, target)
            self.assertIn(label, " ".join(data["readOnlyBoundary"]["changed"]))

    def test_output_before_failure_blocks(self):
        self.set_ssh({"stdout": self.valid(), "exit": 255})
        self.assertEqual(self.check()[0], 3)

    def test_truncated_reply_without_end_marker_is_invalid(self):
        self.set_ssh({"stdout": f"{self.main_head}\n---LEASE---\n__ABSENT__\n"})
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "INVALID")
        self.assertEqual(code, 3)

    def test_missing_marker_is_diagnosed(self):
        self.set_ssh(self.valid().replace("---END---", ""))
        self.assertIn("end marker count 0", self.check()[1]["remote"]["problems"])

    def test_content_after_end_marker_is_invalid(self):
        self.set_ssh({"stdout": self.valid() + "extra junk\n"})
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "INVALID")

    def test_peer_lease_directory_unavailable_is_unusable_and_blocks(self):
        # R-03: the lease's directory is checked before the file is read.
        self.set_ssh(self.valid(lease="__DIR-UNAVAILABLE__"))
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["remote"], "DIR-UNAVAILABLE")
        self.assertEqual(code, 3)

    def test_ssh_permission_denied_is_refused_and_invalid_not_unreachable(self):
        self.set_ssh({"stdout": "", "stderr": "Permission denied (publickey).\n", "exit": 255})
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "INVALID")
        self.assertEqual(code, 3)

    def test_unreachable_peer_is_not_run_and_counts_as_drift_not_success(self):
        self.set_ssh({"stdout": "", "stderr": "connect refused\n", "exit": 255})
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["remote"], "UNREACHABLE")
        self.assertEqual(data["remote"]["state"], "UNREACHABLE")
        self.assertEqual(data["remote"]["evidence"], "NOT-RUN")
        self.assertEqual(code, 2)
        self.assertTrue(any("peer not verified" in d for d in data["drift"]))

    def test_timeout_covers_peer_child(self):
        self.set_ssh({"child": True, "sleep": 10})
        _, data, _ = self.check()
        self.assertEqual(data["remote"]["state"], "TIMED-OUT")
        self.assertTrue((self.fakebin / "started").exists())
        time.sleep(4.5)
        self.assertFalse((self.fakebin / "survived").exists())

    def test_stalled_peer_is_terminated_within_the_deadline(self):
        # R-02: the whole process tree is killed at the deadline; the check does not wait for the peer.
        self.set_ssh({"stdout": self.valid(), "sleep": 30})
        code, data, _, elapsed = self.pwsh(SCRIPT)
        self.assertEqual(data["remote"]["state"], "TIMED-OUT")
        self.assertLess(elapsed, 25)
        self.assertEqual(code, 2)

    def test_peer_head_differing_from_main_is_drift_only(self):
        self.set_ssh(self.valid(head="b" * 40))
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "VALID")
        self.assertTrue(any("peer HEAD differs" in d for d in data["drift"]))
        self.assertEqual(code, 2)

    def test_mutation_of_a_protected_file_during_the_remote_window_blocks(self):
        # Negative control for the read-only boundary: a write made by the peer call is reported and blocks.
        target = self.project / ".claude" / "settings.local.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text('{"hooks": {}}', encoding="utf-8")
        self.set_ssh({"stdout": self.valid(), "mutate": {"path": str(target), "text": '{"hooks": {"x": 1}}'}})
        code, data, _ = self.check()
        self.assertFalse(data["readOnlyBoundary"]["unchanged"])
        self.assertIn("project[", " ".join(data["readOnlyBoundary"]["changed"]))
        self.assertEqual(code, 3)


@NEEDS_WINDOWS
class RefsAndCoreTests(Fixture):
    def test_shadow_executables_cannot_supply_git_or_tar(self):
        self.approve()
        for name in ("git.exe", "tar.exe"):
            (self.repo / name).write_bytes(b"invalid executable")
        self.cwd = self.repo
        _, data, _ = self.check("-Deep")
        self.assertEqual(data["refs"]["head"], self.main_head)
        self.assertEqual(data["refs"]["mainCore"], self.core_path.parent.name)
        self.assertTrue(data["trustSource"]["exported"])
        self.assertIn("PASS", [row["status"] for row in data["deep"]])

    def test_missing_tar_cannot_default_to_current_directory(self):
        self.cwd = self.repo
        (self.repo / "tar.exe").write_bytes(b"invalid executable")
        self.path_env = os.pathsep.join(str(Path(shutil.which(n)).parent)
                                       for n in ("git.exe", "pwsh.exe"))
        code, data, err = self.check("-Deep")
        self.assertNotEqual(code, 0)
        self.assertEqual((code, data["exitCode"], data["verdict"]), (3, 3, "BLOCKED"))
        self.assertIn("Required application tar.exe", err)
        self.assertIn("tar.exe", data["toolError"])
        self.assertIsNone(data["readOnlyBoundary"]["unchanged"])
        self.assertFalse(data["lease"]["eligibleForWrite"])

    def test_missing_git_is_structured_and_wrapper_stops(self):
        self.path_env = str(Path(shutil.which("pwsh.exe")).parent)
        for invoke in (self.check, self.wrapper):
            code, data, err = invoke()
            self.assertEqual((code, data["exitCode"], data["verdict"]), (3, 3, "BLOCKED"), err)
            self.assertIn("git.exe", data["toolError"])
            self.assertEqual(data["remote"]["evidence"], "NOT-RUN")
            self.assertEqual(self.ssh_calls(), 0)

    def test_tools_reached_through_a_junction_are_ineligible(self):
        self.approve()
        alias = self.base / "alias"
        (self.fakebin / "python.exe").write_bytes(b"invalid executable")
        subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(alias), str(self.fakebin)],
                       check=True, capture_output=True, timeout=15)
        self.path_env = os.pathsep.join([str(alias), os.environ["PATH"]])
        _, data, err = self.check("-Deep")
        self.assertEqual(data["deep"][0]["status"], "PASS", err)
        self.assertTrue(data["readOnlyBoundary"]["unchanged"])

    def test_system_tar_precedes_incompatible_path_tar(self):
        self.approve()
        (self.fakebin / "tar.exe").write_bytes(b"invalid executable")
        self.path_env = os.pathsep.join([str(self.fakebin), os.environ["PATH"]])
        _, data, err = self.check("-Deep")
        self.assertTrue(data["trustSource"]["exported"], err)
        self.assertEqual(data["deep"][0]["status"], "PASS")

    def test_repo_python_and_explicit_project_ssh_are_ineligible(self):
        self.approve()
        for name in ("git.exe", "python.exe", "ssh.exe"):
            (self.repo / name).write_bytes(b"invalid executable")
        self.path_env = os.pathsep.join([str(self.repo), os.environ["PATH"]])
        _, data, err = self.check("-Deep", "-RemoteAlias", "testbox", "-SshExecutable",
                                  str(self.repo / "ssh.exe"), alias=None)
        self.assertEqual(data["deep"][0]["status"], "PASS", err)
        self.assertEqual(data["remote"]["state"], "SSH-UNAVAILABLE")
        self.assertEqual(data["remote"]["problems"], ["no eligible ssh.exe"])
        self.assertEqual(self.ssh_calls(), 0)

    def test_default_ssh_and_python_ignore_relative_and_working_directory(self):
        self.cwd = self.fakebin
        for name in ("python.exe", "ssh.exe"):
            (self.fakebin / name).write_bytes(b"invalid executable")
        folders = [Path(shutil.which(n)).parent for n in ("git.exe", "pwsh.exe")]
        self.assertFalse(any((d / "ssh.exe").exists() for d in folders))
        self.path_env = os.pathsep.join([".", str(self.fakebin), *map(str, folders)])
        _, data, _ = self.check("-RemoteAlias", "testbox", alias=None)
        self.assertEqual(data["remote"]["problems"], ["no eligible ssh.exe"])
        self.assertIn("python not found on PATH: smoke and compatibility cannot run", data["drift"])

    def test_divergent_head_and_origin_are_separate_drift(self):
        git(self.repo, "checkout", "-q", "-b", "other")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "different")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        _, data, _ = self.check()
        self.assertIn("local main differs from origin/main", data["drift"])
        self.assertIn("HEAD " + data["refs"]["head"] + " differs from local main", data["drift"])

    def test_absent_installation_is_drift(self):
        (self.home / "installation.json").unlink()
        self.assertIn("no installation.json under DuneHome", self.check()[1]["drift"])

    def test_matching_but_failing_smoke_is_drift(self):
        core = self.repo / "src/dune_hooks/core.py"
        for status, reason in [(1, "smoke failed"), (0, "smoke printed no version")]:
            core.write_bytes(f"raise SystemExit({status})\n".encode())
            git(self.repo, "commit", "-qam", "test smoke")
            path = self.home / "releases" / sha256_bytes(core.read_bytes()) / "core.py"
            path.parent.mkdir()
            shutil.copyfile(core, path)
            f = self.home / "installation.json"
            manifest = json.loads(f.read_bytes())
            manifest["claudeProjects"][str(self.project)]["core"] = str(path)
            f.write_text(json.dumps(manifest), encoding="utf8")
            _, data, _ = self.check()
            self.assertTrue(any(reason in d for d in data["drift"]), data["drift"])

    def test_check_preserves_external_project_and_index(self):
        def contents():
            return {str(p): sha256_bytes(p.read_bytes()) for root in (self.repo, self.project, self.home)
                    for p in root.rglob("*") if p.is_file()}
        file = self.repo / "src/dune_hooks/core.py"
        os.utime(file, (1600000000, 1600000000))
        before = contents()
        _, data, _ = self.check("-Deep")
        self.assertEqual(before, contents())
        self.assertTrue(data["readOnlyBoundary"]["unchanged"])

    def test_git_status_disables_optional_writes_and_fsmonitor(self):
        trace = self.base / "git-events.json"
        self.env_extra = {"GIT_TRACE2_EVENT": str(trace)}
        self.check()
        commands = [json.loads(line) for line in trace.read_text(encoding="utf8").splitlines()]
        status = [r["argv"] for r in commands if r["event"] == "start" and "status" in r["argv"]]
        self.assertTrue(status)
        for command in status:
            self.assertIn("--no-optional-locks", command)
            self.assertIn("core.fsmonitor=false", command)

    def test_missing_python_reports_drift(self):
        # Limit discovery to the fixture's child, never change the parent environment.
        self.path_env = os.pathsep.join(str(Path(shutil.which(n)).parent)
                                       for n in ("git.exe", "pwsh.exe"))
        _, data, _ = self.check()
        self.assertIn("python not found on PATH: smoke and compatibility cannot run", data["drift"])

    def test_each_ref_is_reported_separately(self):
        code, data, _ = self.check()
        refs = data["refs"]
        self.assertEqual(refs["head"], self.main_head)
        self.assertEqual(refs["localMain"], self.main_head)
        self.assertIn("NOT FOUND", refs["originMain"])
        self.assertIn("origin/main ref not found", " ".join(data["drift"]))

    def test_check_writes_nothing_to_the_measured_scopes(self):
        code, data, _ = self.check()
        self.assertTrue(data["readOnlyBoundary"]["unchanged"])
        self.assertEqual(data["readOnlyBoundary"]["changed"], [])

    def test_dirty_worktree_is_drift(self):
        (self.repo / "scratch.txt").write_text("x", encoding="utf-8")
        code, data, _ = self.check()
        self.assertTrue(any("worktree dirty" in d for d in data["drift"]))

    def test_uncommitted_core_edit_is_not_the_trusted_source(self):
        # C-02: the worktree's Core is never the code that runs; drift names the difference.
        core = self.repo / "src" / "dune_hooks" / "core.py"
        core.write_bytes(core.read_bytes() + b"\n# uncommitted\n")
        code, data, _ = self.check("-Deep")
        self.assertTrue(any("worktree core.py differs" in d for d in data["drift"]))
        self.assertNotEqual(data["deep"][0]["status"], "EXIT-NONZERO")

    def test_tampered_installed_core_is_not_executed(self):
        # C-03/IN-06: bytes that do not match the release folder are never executed.
        self.core_path.write_bytes(self.core_path.read_bytes() + b"# tampered\n")
        code, data, _ = self.check()
        self.assertFalse(data["installed"][0]["intact"])
        self.assertFalse(data["installed"][0]["trustedToExecute"])
        self.assertIsNone(data["installed"][0]["smoke"])
        self.assertTrue(any("failed hash verification" in d for d in data["drift"]))

    def test_installed_core_outside_releases_is_not_executed(self):
        outside = self.base / "outside-core.py"
        outside.write_bytes(self.core_path.read_bytes())
        manifest = self.home / "installation.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["claudeProjects"][str(self.project)]["core"] = str(outside)
        manifest.write_text(json.dumps(data), encoding="utf-8")
        code, out, _ = self.check()
        # The install also records an agent entry; select the entry that points at the moved file.
        moved = [i for i in out["installed"] if str(i["core"]).lower() == str(outside).lower()]
        self.assertEqual(len(moved), 1, out["installed"])
        self.assertFalse(moved[0]["trustedToExecute"])
        self.assertIsNone(moved[0]["smoke"])

    def test_installed_core_matching_main_is_proven_and_smoked(self):
        code, data, _ = self.check()
        self.assertTrue(data["installed"][0]["trustedToExecute"])
        self.assertEqual(data["smoke"][0]["exit"], 0)
        self.assertTrue(data["smoke"][0]["version"])

    def test_git_failure_is_reported_not_ignored(self):
        # C-04/IN-03: a repository root that is not a Git repository must produce drift, not a clean state.
        not_git = self.base / "not-git"
        not_git.mkdir()
        code, data, _, _ = self.pwsh(SCRIPT, "-RepoRoot", str(not_git), alias=None)
        self.assertIsNotNone(data)
        self.assertTrue(any("git status failed" in d for d in data["drift"]))
        self.assertTrue(any("git rev-parse HEAD failed" in d for d in data["drift"]))


@NEEDS_WINDOWS
class ManifestTests(Fixture):
    def _write_manifest(self, obj):
        (self.home / "installation.json").write_text(json.dumps(obj), encoding="utf-8")

    def test_project_without_core_is_invalid(self):
        self._write_manifest({"schemaVersion": 1, "agents": {}, "claudeProjects": {str(self.project): {}}})
        code, data, _ = self.check()
        self.assertEqual(code, 3)
        self.assertTrue(any("no string core" in v for v in data["manifest"]["problems"]))

    def test_string_schema_version_is_invalid_and_blocks(self):
        self._write_manifest({"schemaVersion": "1", "agents": {}, "claudeProjects": {}})
        code, data, _ = self.check()
        self.assertEqual(data["manifest"]["state"], "INVALID")
        self.assertEqual(code, 3)

    def test_malformed_json_is_invalid_and_blocks(self):
        (self.home / "installation.json").write_text("{", encoding="utf-8")
        code, data, _ = self.check()
        self.assertEqual(code, 3)

    def test_empty_registry_is_drift_not_success(self):
        self._write_manifest({"schemaVersion": 1, "agents": {}, "claudeProjects": {}})
        code, data, _ = self.check()
        self.assertEqual(data["manifest"]["state"], "EMPTY")
        self.assertTrue(any("records no installed Core" in d for d in data["drift"]))
        self.assertEqual(code, 2)

    def test_guidance_that_is_not_an_object_is_invalid_and_blocks(self):
        data = json.loads((self.home / "installation.json").read_text(encoding="utf-8"))
        data["guidance"] = []
        self._write_manifest(data)
        code, out, _ = self.check()
        self.assertEqual(out["manifest"]["state"], "INVALID")
        self.assertEqual(code, 3)

    def test_valid_manifest_with_real_registration_is_valid(self):
        code, data, _ = self.check()
        self.assertEqual(data["manifest"]["state"], "VALID")


@NEEDS_WINDOWS
class CompatValidationTests(Fixture):
    """Compatibility runs from refs/heads/main:src, exported to a temporary folder (C-02, C-04, C-05)."""

    def _commit_main_cli(self, body):
        """Commit a cli.py whose main() runs `body`; the bootstrap calls cli.main(argv), as the real cli does."""
        indented = "".join("    " + line + "\n" for line in body.splitlines())
        cli = self.repo / "src" / "dune_hooks" / "cli.py"
        cli.write_text("import sys\n\ndef main(argv=None):\n" + indented + "    return 0\n", encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "fake compat output")
        self.main_head = git(self.repo, "rev-parse", "HEAD")

    def _deep_row(self):
        code, data, _ = self.check("-Deep")
        return code, data, [r for r in data["deep"] if r.get("registered")][0]

    def test_real_core_with_current_approval_passes_end_to_end(self):
        self.approve()
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "PASS", row)
        self.assertEqual(row["predictedApproval"], "current")
        self.assertEqual(row["expectedCoreSha"], self.core_path.parent.name)

    def test_real_core_without_approval_is_reapproval_required_not_pass(self):
        code, data, row = self._deep_row()
        self.assertNotEqual(row["status"], "PASS")
        self.assertEqual(row["status"], "REAPPROVAL-REQUIRED")
        self.assertEqual(code, 2)

    def test_worktree_cli_is_never_executed(self):
        # C-02: a worktree cli.py that would print a fake PASS must not run; the exported main decides.
        (self.repo / "src" / "dune_hooks" / "cli.py").write_text("import sys; sys.exit(9)\n", encoding="utf-8")
        self.approve()
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "PASS", row)

    def test_deep_uses_main_even_on_another_committed_branch(self):
        self.approve()
        git(self.repo, "checkout", "-qb", "topic")
        self._commit_main_cli("raise SystemExit(42)")
        self.assertEqual(self._deep_row()[2]["status"], "PASS")

    def test_compat_claiming_writes_is_rejected(self):
        self._commit_main_cli("""print('{"writes":"project","approvalGranted":false,"installedCores":[]}')""")
        self.assertEqual(self._deep_row()[2]["status"], "CONTRACT-VIOLATION")

    def test_stale_and_non_boolean_approval(self):
        expr = ("[{'scope': 'claude project ' + proj, 'sha256': sha, 'integrity': 'verified', "
                "'predictedApproval': 'stale'}]")
        self._fake_compat(expr)
        self.assertEqual(self._deep_row()[2]["status"], "REAPPROVAL-REQUIRED")
        self._fake_compat(expr, "0")
        self.assertEqual(self._deep_row()[2]["status"], "CONTRACT-VIOLATION")

    def test_main_cli_with_non_json_output_is_parse_failed(self):
        self._commit_main_cli("print('not json')\n")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "PARSE-FAILED")
        self.assertEqual(code, 2)

    def test_main_cli_nonzero_exit_is_not_pass(self):
        self._commit_main_cli("import sys\nsys.exit(3)\n")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "EXIT-NONZERO")

    def _fake_compat(self, installed_cores_expr, approval_granted="False"):
        body = (
            "import json, sys, pathlib\n"
            "home = pathlib.Path(sys.argv[sys.argv.index('--home') + 1])\n"
            "proj = sys.argv[sys.argv.index('--project') + 1]\n"
            "manifest = json.loads((home / 'installation.json').read_text(encoding='utf-8'))\n"
            "sha = pathlib.Path(manifest['claudeProjects'][proj]['core']).parent.name\n"
            f"cores = {installed_cores_expr}\n"
            f"print(json.dumps({{'writes': 'none', 'approvalGranted': {approval_granted}, 'installedCores': cores}}))\n"
        )
        self._commit_main_cli(body)

    def test_incompatible_predicted_approval_blocks(self):
        self._fake_compat("[{'scope': 'claude project ' + proj, 'sha256': sha, 'integrity': 'verified', "
                          "'predictedApproval': 'incompatible: installed Core does not support rules'}]")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "INCOMPATIBLE")
        self.assertEqual(code, 3)

    def test_same_sha_under_another_scope_is_not_this_projects_core(self):
        # C-05: matching on the sha alone would accept this; the project's scope must match too.
        self._fake_compat("[{'scope': 'claude project /elsewhere', 'sha256': sha, 'integrity': 'verified', "
                          "'predictedApproval': 'current'}]")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "CORE-NOT-LISTED")
        self.assertNotEqual(row["status"], "PASS")

    def test_approval_granted_true_is_a_contract_violation(self):
        self._fake_compat("[{'scope': 'claude project ' + proj, 'sha256': sha, 'integrity': 'verified', "
                          "'predictedApproval': 'current'}]", approval_granted="True")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "CONTRACT-VIOLATION")
        self.assertNotEqual(row["status"], "PASS")

    def test_unverified_integrity_is_not_pass(self):
        self._fake_compat("[{'scope': 'claude project ' + proj, 'sha256': sha, 'integrity': 'tampered', "
                          "'predictedApproval': 'current'}]")
        code, data, row = self._deep_row()
        self.assertEqual(row["status"], "CORE-MISMATCH")

    def test_registered_codex_project_gets_a_not_covered_row_and_is_drift(self):
        # C-06: a Codex project recorded under guidance is listed, never silently absent from the result.
        manifest = self.home / "installation.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        codex_root = self.base / "codex-project"
        data["guidance"] = {str(codex_root / "AGENTS.md"): {}}
        manifest.write_text(json.dumps(data), encoding="utf-8")
        code, out, _ = self.check("-Deep")
        rows = [r for r in out["deep"] if r.get("agent") == "codex"]
        self.assertEqual(len(rows), 1, out["deep"])
        self.assertEqual(rows[0]["status"], "NOT-COVERED")
        self.assertTrue(any("NOT-COVERED" in d for d in out["drift"]))
        self.assertIn("Claude-only", out["coverage"]["codex"])
        self.assertEqual(code, 2)

    def test_deep_rows_stay_a_list_when_there_is_one_registered_project(self):
        # W-02: one element must not unroll into a bare object.
        code, data, _ = self.check("-Deep")
        self.assertIsInstance(data["deep"], list)

    def test_deep_with_no_registered_claude_project_is_still_a_one_row_list(self):
        # W-03: with no Claude project the only row is the repository root; it must stay in an array, in the check
        # and in the wrapper's final output.
        (self.home / "installation.json").write_text(
            json.dumps({"schemaVersion": 1, "agents": {}, "claudeProjects": {}}), encoding="utf-8")
        code, data, _ = self.check("-Deep")
        self.assertIsInstance(data["deep"], list, data["deep"])
        self.assertEqual(len(data["deep"]), 1)
        self.assertEqual(data["deep"][0]["status"], "UNREGISTERED")
        wcode, wdata, _ = self.wrapper()
        self.assertIsInstance(wdata["deep"], list, wdata["deep"])
        self.assertEqual(len(wdata["deep"]), 1)


@NEEDS_WINDOWS
class WrapperContractTests(Fixture):
    def test_wrapper_retains_unique_first_drift_and_blocks_bad_second(self):
        wrapper = self.base / WRAPPER.name
        shutil.copyfile(WRAPPER, wrapper)
        check = self.base / SCRIPT.name
        first = """param([switch]$Deep)
if (-not $Deep) {
    '{"exitCode":2,"drift":["first-only"],"remote":{"evidence":"NOT-RUN"}}'
    exit 2
}
"""
        check.write_text(first + """'{"exitCode":0,"drift":[],"remote":{"evidence":"NOT-RUN"}}'
exit 0
""", encoding="utf8")
        code, data, _, _ = self.pwsh(wrapper)
        self.assertEqual(code, 2)
        self.assertIn("first-only", data["drift"])
        check.write_text(first + "'invalid'\nexit 0\n", encoding="utf8")
        self.assertEqual(self.pwsh(wrapper)[0], 3)

    def test_blocked_first_check_is_not_escalated(self):
        self._write_manifest_invalid()
        code, data, _ = self.wrapper()
        self.assertEqual(code, 3)
        self.assertFalse(data["escalated"])
        self.assertEqual(data["finalBasis"], "first-check")

    def _write_manifest_invalid(self):
        (self.home / "installation.json").write_text('{"schemaVersion": "1"}', encoding="utf-8")

    def test_drift_escalates_once_and_records_both_checks(self):
        code, data, _ = self.wrapper()
        self.assertTrue(data["escalated"])
        self.assertEqual(data["finalBasis"], "second-check")
        self.assertEqual(len(data["transitions"]), 2)
        self.assertEqual(data["wrapper"], "dune-weekly-switch/3")

    def test_first_check_drift_is_kept_when_the_second_check_is_blocked(self):
        # W-01/W-02: the first result survives; the second check is blocked by a write during its remote window.
        target = self.project / ".claude" / "settings.local.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text("{}", encoding="utf-8")
        self.set_ssh(self.valid(), {"stdout": self.valid(), "mutate": {"path": str(target), "text": '{"x": 1}'}})
        code, data, _ = self.wrapper()
        self.assertEqual(code, 3)
        self.assertEqual(data["verdict"], "BLOCKED")
        self.assertIsNotNone(data["firstCheck"])
        self.assertEqual(data["firstCheck"]["exitCode"], 2)
        self.assertTrue(any("origin/main" in d for d in data["firstCheck"]["drift"]))
        self.assertTrue(any("read-only boundary" in d for d in data["drift"]))

    def test_peer_evidence_lost_between_checks_is_drift(self):
        self.set_ssh(self.valid(), {"stdout": "", "stderr": "connect refused\n", "exit": 255})
        code, data, _ = self.wrapper()
        self.assertTrue(any("peer evidence lost" in d for d in data["drift"]))
        self.assertGreaterEqual(code, 2)

    def test_exit_code_is_an_integer_and_the_worst_of_the_checks(self):
        code, data, _ = self.wrapper()
        self.assertIsInstance(data["exitCode"], int)
        self.assertEqual(code, data["exitCode"])

    def test_wrapper_keeps_the_acceptance_fields_of_the_check(self):
        code, data, _ = self.wrapper()
        for key in ("refs", "installed", "smoke", "path", "lease", "remote", "readOnlyBoundary", "drift", "verdict"):
            self.assertIn(key, data)
        self.assertFalse(data["lease"]["eligibleForWrite"])


@NEEDS_WINDOWS
class MutationKillerTests(Fixture):
    """Negative controls for the surviving mutants of tools/deploy/mutants.py (T-01). Each test fails if one
    listed behaviour is removed or inverted."""

    def test_a_healthy_machine_is_ok_with_exit_zero_and_no_drift(self):  # M06, M07
        self.healthy()
        code, data, _ = self.check()
        self.assertEqual(data["verdict"], "OK", data.get("drift"))
        self.assertEqual(code, 0)
        self.assertEqual(data["drift"], [])

    def test_the_wrapper_exits_zero_when_healthy_and_two_on_drift(self):  # M25
        self.healthy()
        code, data, _ = self.wrapper()
        self.assertEqual(code, 0, data)
        self.assertEqual(data["verdict"], "OK")
        # Without dune on PATH the first check is DRIFT and the wrapper must say so in its exit code.
        for entry in list(self.scripts.iterdir()):
            entry.unlink()
        code, data, _ = self.wrapper()
        self.assertEqual(code, 2, data)
        self.assertEqual(data["verdict"], "DRIFT")

    def test_the_wrapper_never_exits_zero_without_a_parseable_first_check(self):  # M25, the early exit
        # An invalid alias is a usage error: the check exits 4 before it writes any JSON, so the first check has no
        # parseable result. The wrapper must report that exit code, not 0.
        code, data, _ = self.wrapper(alias="bad alias!")
        self.assertEqual(code, 4, data)
        self.assertNotEqual(code, 0)

    def test_a_self_held_lease_never_grants_write_eligibility(self):  # M01
        (self.home / "deploy-lease.json").write_text(json.dumps({"holder": "testbox"}), encoding="utf-8")
        code, data, _ = self.check()
        self.assertEqual(data["lease"]["decision"], "HELD-BY-THIS")
        self.assertIs(data["lease"]["eligibleForWrite"], False)

    def test_a_self_held_record_does_not_hide_invalid_peer_evidence(self):  # M04
        (self.home / "deploy-lease.json").write_text(json.dumps({"holder": "testbox"}), encoding="utf-8")
        self.set_ssh("abc\n")  # not a complete reply: INVALID
        code, data, _ = self.check()
        self.assertEqual(data["remote"]["evidence"], "INVALID")
        self.assertEqual(data["lease"]["decision"], "INVALID-EVIDENCE")
        self.assertNotEqual(data["lease"]["decision"], "HELD-BY-THIS")
        self.assertEqual(code, 3)

    def test_an_installed_core_that_differs_from_main_is_drift(self):  # M15
        core = self.repo / "src" / "dune_hooks" / "core.py"
        core.write_text(core.read_text(encoding="utf-8") + "\n# fixture change after install\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "fixture change")
        code, data, _ = self.check()
        self.assertFalse(data["installed"][0]["trustedToExecute"])
        self.assertIsNone(data["installed"][0]["smoke"])
        # Anchored on the installed-Core message: "worktree core.py differs from local main core.py" also contains
        # the words "differs from local main core" and must not satisfy this test.
        self.assertTrue(any(d.startswith("installed Core ") and "differs from local main core" in d for d in data["drift"]),
                        data["drift"])
        self.assertEqual(code, 2)

    def test_a_missing_dune_command_is_drift(self):  # M16
        self.healthy()
        (self.scripts / "dune.cmd").unlink()  # the only dune is gone; nothing else on PATH is used
        code, data, _ = self.check()
        self.assertIn("dune command not resolvable on PATH", data["drift"])
        self.assertEqual(code, 2)

    def test_foreign_dune_is_reported(self):
        self.healthy()
        shutil.move(self.scripts / "dune.cmd", self.fakebin / "dune.cmd")
        self.path_env = str(self.fakebin) + os.pathsep + self.path_env
        self.assertTrue(any("not from the user Scripts" in v for v in self.check()[1]["drift"]))

    def test_several_dune_commands_on_path_are_drift(self):  # M17
        self.healthy()
        other = self.base / "other-bin"
        other.mkdir()
        (other / "dune.cmd").write_text("@exit /b 0\r\n", encoding="utf-8")
        self.path_env = os.pathsep.join([str(other), self.path_env])
        code, data, _ = self.check()
        self.assertIn("PATH resolves 2 dune commands", data["drift"])
        self.assertEqual(code, 2)

    def test_a_scripts_directory_missing_from_path_is_drift(self):  # M18
        self.healthy()
        other = self.base / "other-bin"
        other.mkdir()
        (other / "dune.cmd").write_text("@exit /b 0\r\n", encoding="utf-8")
        # PATH keeps a dune outside Scripts and no Scripts entry at all.
        self.path_env = os.pathsep.join([str(other), *self.tool_paths])
        code, data, _ = self.check()
        self.assertIn("user Scripts directory is not on PATH", data["drift"])
        self.assertEqual(code, 2)


class NonWindowsGateTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32" or shutil.which("pwsh") is None, "only meaningful on non-Windows with pwsh")
    def test_check_refuses_non_windows_with_usage_exit(self):
        proc = subprocess.run(["pwsh", "-NoProfile", "-File", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)


def load_helper(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InventoryTests(unittest.TestCase):
    def test_bridge_activity_stops_installation_even_with_authorized_writes(self):
        inventory = load_helper(DEPLOY / "deployment_inventory.py")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp).resolve()
            runtime = tree / ".agent-bridge" / "fixture"
            runtime.parent.mkdir()
            runtime.write_bytes(b"quiet")
            target = tree / "installation.json"
            policy = {"trees": [str(tree)], "files": [], "allowFiles": [str(target)],
                      "newBackupRoot": str(tree / "backups")}
            before = inventory.snapshot(policy)
            target.write_bytes(b"authorized")
            self.assertTrue(inventory.compare(policy, before, inventory.snapshot(policy))["withinScope"])
            runtime.write_bytes(b"active")
            result = inventory.compare(policy, before, inventory.snapshot(policy))
            self.assertFalse(result["withinScope"])
            self.assertEqual(result["unexpected"], [str(runtime)])

    def test_install_window_is_independent_of_check_window(self):
        script = DEPLOY / "deployment_inventory.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            home.mkdir()
            (home / "old").write_text("a")
            hook = root / "settings.json"
            hook.write_text("hook")
            policy = root / "policy.json"
            policy.write_text(json.dumps({"trees": [str(home)], "files": [str(hook)],
                                          "allowFiles": [str(home / "old")],
                                          "newBackupRoot": str(home / "backups")}))
            before = root / "before.json"

            def invoke(name, expected):
                dest = root / name
                cmd = [sys.executable, "-I", "-B", str(script), str(policy), str(dest)]
                if dest != before:
                    cmd.extend(["--before", str(before)])
                proc = subprocess.run(cmd, capture_output=True)
                self.assertEqual(proc.returncode, expected, proc.stderr)
                if expected in (0, 3):
                    return json.loads(dest.read_bytes())
            invoke("before.json", 0)
            (home / "old").write_text("b")
            journal = home / "backups" / "session" / "restore.json"
            journal.parent.mkdir(parents=True)
            journal.write_text("{}")
            self.assertEqual(len(invoke("good", 0)["changed"]), 2)
            hook.unlink()
            loose = home / "backups" / "unrelated"
            loose.write_text("unexpected")
            rogue = home / "old-extra"
            rogue.write_text("unexpected")
            self.assertCountEqual(invoke("bad", 3)["unexpected"], [str(hook), str(rogue), str(loose)])
            policy.write_bytes(policy.read_bytes() + b" ")
            invoke("mismatch", 1)


class RehearsalTests(unittest.TestCase):
    def test_historical_import_binds_git_calls_to_the_selected_executable(self):
        rh = load_helper(REHEARSAL)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "historical.py"
            path.write_bytes(b"import subprocess\ndef version(): return subprocess.run(['git', '--version'])\n")
            chosen = rh.resolve_git()
            name = "fixture_historical_binding"
            with mock.patch.dict(sys.modules), mock.patch.object(rh, "resolve_git", return_value=chosen):
                historical = rh.load_module(path, name)
                with mock.patch.object(rh.subprocess, "run") as called:
                    historical.version()
                    called.assert_called_once_with([chosen, "--version"])
            self.assertTrue(Path(chosen).is_absolute())

    def test_no_relative_checkout_or_current_directory_git(self):
        rh = load_helper(REHEARSAL)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            repo, cwd, trusted = base / "repo", base / "cwd", base / "trusted"
            binary = "git.exe" if os.name == "nt" else "git"
            for folder in (repo / "bin", cwd, trusted):
                folder.mkdir(parents=True)
                item = folder / binary
                item.write_bytes(b"never executed")
                item.chmod(0o755)
            with mock.patch.object(Path, "cwd", return_value=cwd):
                bad = os.pathsep.join(["", ".", "relative", str(repo / "bin"), str(cwd)])
                with self.assertRaises(FileNotFoundError):
                    rh.resolve_git(repo, bad)
                selected = rh.resolve_git(repo, bad + os.pathsep + str(trusted))
                self.assertEqual(selected, str(trusted / binary))
                with mock.patch.object(subprocess, "run") as called:
                    rh.FixtureProcesses(selected).run(["git", "version"], check=True)
                    called.assert_called_once_with([selected, "version"], check=True)

    def test_simulated_live_change_fails_rehearsal(self):
        rh = load_helper(REHEARSAL)
        with mock.patch.object(sys, "path", [str(ROOT / "src"), *sys.path]):
            from dune_hooks import core
        original_git = core.GIT_EXECUTABLE
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / "report"
            hook = root / "fake.json"
            hook.write_text("before")
            before = rh.live_scope(root / "home", {"hook": hook})
            hook.write_text("after")
            after = rh.live_scope(root / "home", {"hook": hook})
            self.assertNotEqual(before, after)
            with mock.patch.object(rh, "live_scope", side_effect=[before, after]), \
                    mock.patch.object(rh, "run_stages"), mock.patch.object(rh, "run_upgrade"), \
                    mock.patch.object(rh, "run_fault_matrix"), \
                    mock.patch.object(rh.tempfile, "mkdtemp", return_value=str(root)):
                self.assertEqual(rh.main(["--evidence-dir", str(evidence)]), 1)
            self.assertEqual(core.GIT_EXECUTABLE, original_git)
            self.assertIs(json.loads((evidence / "rehearsal.json").read_bytes())["checks"]["live-scope-unchanged"], False)

    def test_unrestored_upgrade_and_fault_matrix_are_rejected(self):
        rh = load_helper(REHEARSAL)
        core = rh.load_module(ROOT / "src/dune_hooks/core.py", "upgrade_core")
        restore = core.restore

        def corrupt(journal, home, **kwargs):
            value = restore(journal, home, **kwargs)
            (home.parent / "unexpected.txt").write_text("extra")
            return value

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core, "restore", corrupt):
            report, checks = {}, {}
            with mock.patch.object(sys, "path", [str(ROOT / "src"), *sys.path]):
                # Match rehearsal.main and Core when Windows TEMP uses an 8.3 alias.
                base = Path(tmp).resolve(strict=True)
                rh.run_upgrade(core, ROOT, base, report, checks, None)
                rh.run_fault_matrix(core, ROOT, base, report, checks)
            self.assertIs(checks["U-rollback-restores-state"], False)
            self.assertIs(checks["F-every-failure-restored"], False)

    def test_failed_restore_compares_against_pre_attempt_state(self):
        rh = load_helper(REHEARSAL)
        core = rh.load_module(ROOT / "src/dune_hooks/core.py", "stage_core")
        restore = core.restore
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            def corrupt_second(*args, **kwargs):
                value = restore(*args, **kwargs)
                if patched.call_count == 2:
                    (base / "stages/extra.txt").write_text("not restored")
                return value
            checks = {}
            with mock.patch.object(core, "restore", side_effect=corrupt_second) as patched:
                rh.run_stages(core, base / "stages", {}, checks)
            self.assertIs(checks["C-restore-equals-S1"], True)
            self.assertIs(checks["E-restore-equals-state-before-attempt"], False)


    def test_isolated_rehearsal_passes_and_leaves_the_live_scope_unchanged(self):
        with tempfile.TemporaryDirectory() as evidence:
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(REHEARSAL), "--evidence-dir", evidence],
                                  capture_output=True, text=True, timeout=900)
            report = json.loads((Path(evidence) / "rehearsal.json").read_text(encoding="utf-8"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(report["passed"])
        self.assertTrue(report["liveScope"]["unchanged"])
        self.assertEqual(len(report["faultInjection"]), 18)
        self.assertTrue(all(row["restoredToStart"] is True for row in report["faultInjection"]))
        self.assertTrue(report["checks"]["live-sensitivity-control"])


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.sop = SOP.read_text(encoding="utf-8")
        self.checklist = CHECKLIST.read_text(encoding="utf-8")
        self.preflight = PREFLIGHT.read_text(encoding="utf-8")

    def test_installation_measurement_and_scope_are_explicit(self):
        for text in (self.sop, self.checklist, self.preflight):
            for key in ("before.json", "after.json", "CLAUDE.md", "PUB-tool",
                        r".claude\settings.json", r".codex\hooks.json"):
                self.assertIn(key, text, key)
            self.assertNotRegex(text, r"readOnlyBoundary(?:\.changed)?.{0,6}(?:只含|會列出本次寫入)")
        self.assertIn("唯一可進入 §7", self.sop)
        self.assertIn("正式部署目標尚未核准", self.preflight)
        self.assertIn("8b8ed60c6ba00c8f3b483890dbc32502bd6f2926", self.preflight)
        self.assertIn("deployment_inventory.py", self.sop)

    def test_preflight_and_batch_require_quiescence_and_path_before_install(self):
        for file in (self.sop, self.checklist, self.preflight):
            self.assertIn("PATH 預檢 → 靜止確認 → 安裝前清單 → 授權安裝 → 安裝後清單 → 完整性與相容性驗證 → Native Hook Trust Review → Smoke Test → 恢復背景活動", file)
            for term in ("Agent Bridge", ".agent-bridge", "quiet.json", "pip", "回滾"):
                self.assertIn(term, file)
        batch = self.preflight.split("### 可整批授權")[1].split("**不在批次授權內")[0]
        self.assertLess(batch.index("-CheckOnly"), batch.index("安裝 HH 指定"))
        self.assertLess(batch.index("after.json"), batch.index("Native Hook Trust Review"))
        self.assertLess(batch.index("Native Hook Trust Review"), batch.index("Smoke Test"))

    def test_sop_names_every_check_state_and_decision(self):
        for state in ("ABSENT", "RELEASED", "INVALID-LEASE", "NOT-REGULAR", "READ-FAILED", "UNCONFIGURED",
                      "UNREACHABLE", "DIR-UNAVAILABLE", "INVALID-EVIDENCE", "HELD-BY-OTHER", "HELD-BY-THIS",
                      "UNVERIFIED", "NO-OWNERSHIP-SOURCE", "REAPPROVAL-REQUIRED", "INCOMPATIBLE"):
            self.assertIn(state, self.sop, state)

    def test_sop_has_no_stale_states_from_the_first_round(self):
        self.assertIsNone(re.search(r"\bFREE\b", self.sop))
        self.assertIsNone(re.search(r"\bINCOMPLETE\b", self.sop))

    def test_no_document_offers_lease_writes_or_overrides_as_an_action(self):
        for text in (self.sop, self.checklist, self.preflight):
            self.assertIsNone(re.search(r"(?i)acquire ?lease|release ?lease|override", text) and
                              re.search(r"(?i)run .*(acquire|release|override)", text))

    def test_batch_write_set_lists_the_hook_settings_it_changes(self):
        self.assertRegex(self.preflight, r"settings\.local\.json")
        self.assertIn("Native Hook Trust Review", self.preflight)

    def test_preflight_targets_the_main_commit_and_names_the_wrapper(self):
        self.assertIn(TARGET_MAIN, self.preflight)
        self.assertIn("Invoke-WeeklySwitch.ps1", self.checklist)

    def test_checklist_stops_on_blocked_and_never_treats_drift_as_success(self):
        self.assertIn("BLOCKED", self.checklist)
        self.assertIn("DRIFT", self.checklist)

    def test_docs_contain_no_private_network_addresses_or_key_paths(self):
        for text in (self.sop, self.checklist, self.preflight):
            self.assertIsNone(re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text))
            self.assertIsNone(re.search(r"(?i)\.ssh[\\/]|id_(rsa|ed25519)", text))


if __name__ == "__main__":
    unittest.main()
