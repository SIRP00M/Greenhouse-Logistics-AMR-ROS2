"""Shared fixtures for deploy/provisioning regression tests. Everything runs against SAFE MOCKS: throw-away git repos, fake
`uname`/`dpkg-query`/`sudo`/`apt-get`/`systemctl` first on PATH, fake os-release, a fake system python that records pip calls.
No network, no sudo, no apt, no systemd, no real venv is touched. Evidence class: SIMULATED."""
import os, pathlib, stat, subprocess, sys

REPO = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2]))
REAL_PY = "/usr/bin/python3"
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def clean_env(**extra):
    """Environment WITHOUT any AMR_* variable (scripts/amr_env.sh exports them; leaking would aim a script at the real checkout)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("AMR_")}
    env.update(GIT_ENV); env.update(extra)
    return env


def git(cwd, *a, check=True):
    return subprocess.run(["git", *a], cwd=cwd, check=check, capture_output=True, text=True, env=clean_env()).stdout.strip()


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body + "\n"); path.chmod(path.stat().st_mode | stat.S_IEXEC)


def tree_state(root):
    """Hashable snapshot of a directory tree (names, sizes, contents, symlink targets): to prove nothing was changed."""
    out = []
    for p in sorted(pathlib.Path(root).rglob("*")):
        if p.is_symlink(): out.append((str(p), "L", os.readlink(p)))
        elif p.is_file(): out.append((str(p), "F", p.read_bytes()))
        else: out.append((str(p), "D", None))
    return out


def make_upstream(tmp_path):
    """Local 'upstream' with two commits; returns (url, first_sha, second_sha, pinfile)."""
    up = tmp_path / "upstream"; up.mkdir(); git(up, "init", "-q"); git(up, "config", "uploadpack.allowAnySHA1InWant", "true")
    (up / "a.txt").write_text("1"); git(up, "add", "."); git(up, "commit", "-qm", "c1"); c1 = git(up, "rev-parse", "HEAD")
    (up / "a.txt").write_text("2"); git(up, "commit", "-qam", "c2"); c2 = git(up, "rev-parse", "HEAD")
    pin = tmp_path / "test.pin"; pin.write_text(f"SLLIDAR_URL=file://{up}\nSLLIDAR_COMMIT={c1}\n")
    return f"file://{up}", c1, c2, pin


class FakeHost:
    """A pretend Ubuntu/arch host. `calls` = log of every privileged/system command the scripts tried to run."""
    def __init__(self, tmp_path, arch="aarch64", os_id="ubuntu", ver="24.04", dpkg=None):
        self.root = tmp_path / "host"; self.bin = self.root / "bin"; self.bin.mkdir(parents=True)
        self.calls = self.root / "calls.log"; self.calls.write_text("")
        self.dpkg = self.root / "dpkg.db"
        self.dpkg.write_text("".join(f"{k}={v}\n" for k, v in (dpkg or {}).items()))
        self.osrel = self.root / "os-release"; self.osrel.write_text(f'ID={os_id}\nVERSION_ID="{ver}"\n')
        self.home = self.root / "home"; self.home.mkdir()
        c, d = self.calls, self.dpkg
        script(self.bin / "uname", f'[ "$1" = "-m" ] && echo {arch} || /usr/bin/uname "$@"')
        script(self.bin / "dpkg-query", f'p="${{@: -1}}"; s=$(grep "^$p=" "{d}" | tail -1 | cut -d= -f2-); [ -n "$s" ] && printf "%s" "$s" || exit 1')
        script(self.bin / "sudo", f'echo "sudo $*" >> "{c}"; case "$1 $2" in "apt-get install") shift 3; for p in "$@"; do echo "$p=install ok installed" >> "{d}"; done;; esac; '
                                  f'[ "$1" = tee ] && cat >/dev/null; exit 0')
        script(self.bin / "systemctl", f'echo "systemctl $*" >> "{c}"')
        # fake system python: records venv creation, passes `-c` and amr_envcheck.py preflight through to the real python
        script(self.bin / "fakepy", f'''
case "$1" in
  -m) if [ "$2" = venv ]; then echo "venv $*" >> "{c}"; d="${{@: -1}}"; mkdir -p "$d/bin" "$d/lib/python3.12/site-packages"
        printf "home = /usr/bin\\ninclude-system-site-packages = true\\nversion = 3.12.3\\n" > "$d/pyvenv.cfg"
        cp "{self.bin}/fakevenvpy" "$d/bin/python"; fi; exit 0;;
  -c) exec {REAL_PY} "$@";;
  *amr_envcheck.py) exec {REAL_PY} "$@";;
esac; exit 0''')
        script(self.bin / "fakevenvpy", f'''
case "$1" in
  -m) shift; if [ "$1" = pip ]; then shift; echo "pip $*" >> "{c}"; [ "$1" = check ] && echo "No broken requirements found."; fi; exit 0;;
  -c) exec {REAL_PY} "$@";;
  *amr_envcheck.py) exit 0;;
esac; exit 0''')

    def env(self, **extra):
        e = clean_env(PATH=f"{self.bin}:{os.environ['PATH']}", HOME=str(self.home), AMR_OS_RELEASE=str(self.osrel),
                      AMR_SYSTEM_PYTHON=str(self.bin / "fakepy"), AMR_REPO=str(REPO), USER=os.environ.get("USER", "tester"))
        e.update(extra); return e

    def run(self, *cmd, **extra):
        return subprocess.run(["bash", *map(str, cmd)], capture_output=True, text=True, env=self.env(**extra), timeout=120)

    def log(self):
        return self.calls.read_text()
