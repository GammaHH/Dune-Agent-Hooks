"""Runs a command on a real pseudo-terminal, waits for a prompt, sends keystrokes, prints a JSON result.
usage: pty_driver.py <prompt-substring> <keys-as-python-literal> -- command...   (POSIX only)"""
import ast, json, os, pty, select, sys, time

prompt, keys = sys.argv[1], ast.literal_eval(sys.argv[2])
cmd = sys.argv[sys.argv.index('--') + 1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
out = b''
sent = False
deadline = time.time() + 60
status = None
while time.time() < deadline:
    r, _, _ = select.select([fd], [], [], 0.2)
    if r:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            chunk = b''
        if not chunk:
            break
        out += chunk
        if not sent and prompt.encode() in out:
            time.sleep(0.2)
            os.write(fd, keys.encode())
            sent = True
    done, st = os.waitpid(pid, os.WNOHANG)
    if done:
        status = st
        # drain
        try:
            while select.select([fd], [], [], 0.2)[0]:
                chunk = os.read(fd, 65536)
                if not chunk: break
                out += chunk
        except OSError:
            pass
        break
if status is None:
    os.kill(pid, 9); _, status = os.waitpid(pid, 0)
code = os.waitstatus_to_exitcode(status)
print(json.dumps({'promptSeen': sent, 'exit': code, 'output': out.decode('utf8', 'replace')}))
