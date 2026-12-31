"""Install isolated, tested releases of the guitar-pro stdio server."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import fcntl

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("GP_MCP_HOME", "~/.local/share/guitar-pro-mcp")).expanduser().resolve()
PREVIOUS = HOME / "previous.json"
NAME = "guitar-pro"


def read(*args):
    return subprocess.check_output(args, text=True).strip()


def run(*args, cwd=ROOT, env=None):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def current():
    servers = json.loads(read("codex", "mcp", "list", "--json"))
    if not any(s["name"] == NAME for s in servers):
        return None
    item = json.loads(read("codex", "mcp", "get", NAME, "--json"))
    t = item["transport"]
    if (not item["enabled"] or t["type"] != "stdio" or t.get("cwd") or t.get("env_vars")
            or any(item.get(k) is not None for k in (
                "enabled_tools", "disabled_tools", "startup_timeout_sec", "tool_timeout_sec"))
            or len(t.get("args") or []) != 1
            or Path(t["args"][0]).name != "guitar_pro_stdio.py"
            or set(t.get("env") or {}) - {"PATH", "GP8_TEMPLATE"}):
        raise SystemExit("Custom Codex entry detected. Refusing to replace its settings.")
    return dict(command=t["command"], args=t["args"], env=t.get("env") or {})


def activate(entry, old):
    if not os.access(entry["command"], os.X_OK) or not Path(entry["args"][0]).is_file():
        raise SystemExit("Incomplete release. Codex entry unchanged.")
    options = []
    for key, val in entry["env"].items():
        options.extend(["--env", f"{key}={val}"])
    if old:
        pending = HOME / "previous.tmp"
        pending.write_text(json.dumps(old))
    run("codex", "mcp", "add", NAME, *options, "--", entry["command"], *entry["args"])
    if old:
        pending.replace(PREVIOUS)
    elif PREVIOUS.exists():
        PREVIOUS.unlink()
    if current() != entry:
        raise SystemExit("Registration mismatch. Inspect task status before restarting Codex.")
    print("Registered", entry["args"][0], "— restart Codex to reload tools.")


def test(folder):
    python = folder / ".venv/bin/python"
    env = dict(os.environ, TEST_ALPHATAB="1")
    env.pop("GP8_TEMPLATE", None)
    run(python, "-c", "import music21, mcp, guitarpro", cwd=folder, env=env)
    run(python, "-m", "unittest", "discover", "-s", "tests", cwd=folder, env=env)
    # Expected error cases in verify.py produce verbose MCP tracebacks.
    with tempfile.TemporaryFile(mode="w+") as errors:
        result = subprocess.run([python, "verify.py"], cwd=folder, env=env, stderr=errors)
        if result.returncode:
            errors.seek(0)
            sys.stderr.write(errors.read())
            result.check_returncode()


def template(old):
    if os.getenv("GP8_TEMPLATE"):
        return Path(os.environ["GP8_TEMPLATE"]).expanduser().resolve()
    if old:
        if old["env"].get("GP8_TEMPLATE"):
            return Path(old["env"]["GP8_TEMPLATE"]).expanduser().resolve()
        path = Path(old["args"][0]).parent / "src/template.gp"
        if path.is_file():
            return path
    local = ROOT / "src/template.gp"
    return local if local.is_file() else None


def install(action, old):
    for exe in ("git", "uv", "node", "npm", "tar"):
        if not shutil.which(exe):
            raise SystemExit(f"Install {exe} first")
    if int(read("node", "-p", "process.versions.node.split('.')[0]")) < 20:
        raise SystemExit("Use Node.js 20 or later")
    ref = "HEAD"
    if action == "install" and read("git", "status", "--porcelain"):
        print("Installing committed HEAD only. Local edits are excluded.", flush=True)
    if action == "update":
        run("git", "fetch", "--no-tags", "origin", "refs/heads/develop")
        ref = "FETCH_HEAD"
    sha = read("git", "rev-parse", "--verify", ref + "^{commit}")
    source = template(old)
    if source and not source.is_file():
        raise SystemExit(f"Missing GP8 template: {source}")
    folder = Path(tempfile.mkdtemp(prefix=sha[:12]+"-", dir=HOME))
    print("Preparing", folder, flush=True)
    python = folder / ".venv/bin/python"
    try:
        with tempfile.TemporaryFile() as archive:
            subprocess.run(["git", "archive", "--format=tar", sha], stdout=archive, check=True)
            archive.seek(0)
            subprocess.run(["tar", "-xf", "-"], cwd=folder, stdin=archive, check=True)
        run("uv", "venv", "--python", "3.12", ".venv", cwd=folder)
        run("uv", "pip", "install", "--python", python, "-r", "pyproject.toml",
            "-r", "requirements-analysis.txt", "mcp==2.4.1", cwd=folder)
        run("npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit",
            cwd=folder / "src/gp_backend")
        test(folder)
        if source:
            target = folder / "src/template.gp"
            shutil.copyfile(source, target)
            run(python, "-c", "from gp8 import Score; Score('template.gp')", cwd=folder / "src")
        else:
            print("No GP8 template. Creating new native scores will require GP8_TEMPLATE.")
        (folder / "REVISION").write_text(sha)
    except BaseException:
        shutil.rmtree(folder)
        raise
    path = (old or {}).get("env", {}).get("PATH", os.environ["PATH"])
    path = str(Path(shutil.which("node")).parent) + os.pathsep + path
    path = os.pathsep.join(dict.fromkeys(path.split(os.pathsep)))
    if current() != old:
        raise SystemExit("Codex settings changed during install. Kept the tested release.")
    activate(dict(command=str(python), args=[str(folder / "guitar_pro_stdio.py")],
                  env={"PATH": path}), old)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "update", "status", "test", "rollback"])
    action = parser.parse_args().action
    os.chdir(ROOT)
    if action == "test":
        return test(ROOT)
    if action == "status":
        run("codex", "mcp", "get", NAME)
        entry = current()
        if entry:
            rev = Path(entry["args"][0]).parent / "REVISION"
            print("Release:", rev.read_text() if rev.exists() else "unmanaged checkout")
        return
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (HOME / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = current()
        if action == "rollback":
            if not PREVIOUS.is_file():
                raise SystemExit("No previous installation recorded")
            return activate(json.loads(PREVIOUS.read_text()), old)
        install(action, old)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as err:
        sys.exit(str(err))
