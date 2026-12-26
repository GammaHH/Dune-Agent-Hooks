"""Fake ssh for the cross-machine tests. It never touches the network.

The check passes this file through -SshPrefixArguments, so its own arguments (-o options, alias, remote command) are
recorded for independent argument and shell checks. The directory in FAKE_SSH_STATE holds fake_ssh.json, the list of modes; call N uses mode N (the last repeats):

  stdout   text written verbatim to standard output
  stderr   text written to standard error
  exit     exit code (default 0)
  sleep    seconds to wait before replying (used to exercise the deadline)
  mutate   {"path", "text"}: write this file before replying (used for the read-only boundary control)

The call count is kept in calls.txt next to the config.
"""

import json
import os
import pathlib
import sys
import subprocess
import time

state = pathlib.Path(os.environ["FAKE_SSH_STATE"])
(state / "arguments.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
config = json.loads((state / "fake_ssh.json").read_text(encoding="utf-8"))
counter = state / "calls.txt"
call = (int(counter.read_text()) if counter.exists() else 0) + 1
counter.write_text(str(call), encoding="utf-8")
modes = config["modes"]
mode = modes[min(call, len(modes)) - 1]

if "mutate" in mode:
    target = pathlib.Path(mode["mutate"]["path"])
    target.write_text(mode["mutate"]["text"], encoding="utf-8")
if mode.get("child"):
    # Same process tree. Surviving the timeout would leave a delayed marker.
    subprocess.Popen([sys.executable, "-I", "-c",
                      "from pathlib import Path; import time,sys; time.sleep(4); Path(sys.argv[1]).touch()",
                      str(state / "survived")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (state / "started").touch()
if mode.get("sleep"):
    time.sleep(float(mode["sleep"]))
if mode.get("stdout"):
    sys.stdout.buffer.write(mode["stdout"].encode("utf-8"))
    sys.stdout.flush()
if mode.get("stderr"):
    sys.stderr.write(mode["stderr"])
    sys.stderr.flush()
sys.exit(int(mode.get("exit", 0)))
