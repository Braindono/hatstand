#!/usr/bin/env python3
"""steward_run.py: HATSTAND weekly job (Wednesday 09:00): the corpus-steward pass with a pinned model (envoy m-cb3f9dd19143,
rebuilt per m-22ff3d5c22a0 after the operator's test run: a model's Bash call never matched the allowlist).
Step 1, no model (D-db4d3): runs `python3 corpus_index.py --pass --by "Corpus Steward" --trigger scheduled` itself (cwd scripts/,
HARNESS_HOME, HARNESS_OPS_ROOT) and parses its last line "pass exit=N (...) hash=H ... -> digests/<stem>.md". No such line = stop, exit 3.
Step 2, model: claude -p with steward_prompt.md plus the digest path, proof hash and exit names, --model STEWARD_MODEL (default
claude-haiku-5-5), only the harness MCP tools and Read allowed (no Bash), no API key in the env (his subscription login only),
45-minute timeout (exit 124). Usage: python3 steward_run.py [--dry-run]   (dry run: no pass, prints both commands).
Depends on: stdlib, corpus_index.py, the claude CLI."""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))           # harness-ops
SCRIPTS = os.path.join(OPS, "projects", "orchestration", "scripts")
EXCHANGE = os.path.abspath(os.path.join(OPS, "..", "..", "Projects", "Exchange"))
CLAUDE = os.environ.get("CLAUDE_BIN", os.path.expanduser("~/.local/bin/claude"))
MODEL = os.environ.get("STEWARD_MODEL", "claude-haiku-5-5")
H = "mcp__plugin_crew-coordinator_crew-coordinator__"
ALLOWED = [H + t for t in ("harness_register", "harness_recall", "harness_send", "harness_admin", "harness_record")] + ["Read"]
PASS = [sys.executable, "-B", "corpus_index.py", "--pass", "--by", "Corpus Steward", "--trigger", "scheduled"]
LINE = re.compile(r"^pass exit=(\d+) \(([^)]*)\) hash=(\S+) .*-> (\S+\.md)\s*$", re.M)
TIMEOUT = 45 * 60


def run_pass():
    """Returns (exit, names, hash, digest md path) or None when the pass printed no proof line."""
    env = dict(os.environ, HARNESS_HOME=EXCHANGE, HARNESS_OPS_ROOT=OPS)
    r = subprocess.run(PASS, cwd=SCRIPTS, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    sys.stdout.write(r.stdout[-4000:]); sys.stderr.write(r.stderr[-2000:])
    m = None
    for m in LINE.finditer(r.stdout):
        pass
    if not m:
        return None
    md = m.group(4)
    md = md if os.path.isabs(md) else os.path.join(OPS, "projects", "orchestration", md) if md.startswith("digests/") else os.path.join(OPS, md)
    return int(m.group(1)), m.group(2), m.group(3), md


def model_cmd(prompt):
    return [CLAUDE, "-p", prompt, "--model", MODEL, "--allowedTools", ",".join(ALLOWED), "--no-session-persistence"]


def main(argv):
    base = open(os.path.join(HERE, "steward_prompt.md"), encoding="utf-8").read()
    if "--dry-run" in argv:
        print("step 1 (cwd %s): %s" % (SCRIPTS, " ".join(PASS)))
        c = model_cmd("<prompt>"); print("step 2 (cwd %s): %s" % (OPS, " ".join(c))); return 0
    got = run_pass()
    if not got:
        print("steward_run: STOP, the pass printed no proof line; no model run"); return 3
    code, names, h, md = got
    if not os.path.isfile(md):
        print("steward_run: STOP, digest %s not found; no model run" % md); return 3
    prompt = base + "\n\nThe pass already ran (by this script, not you). Digest: %s (json beside it). Proof hash: %s. Exit: %d (%s).\n" % (md, h, code, names or "clean")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    try:
        return subprocess.run(model_cmd(prompt), cwd=OPS, env=env, timeout=TIMEOUT).returncode
    except subprocess.TimeoutExpired:
        print("steward_run: timed out after %d min" % (TIMEOUT // 60)); return 124


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
