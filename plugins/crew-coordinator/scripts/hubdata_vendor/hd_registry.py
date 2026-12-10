# VENDORED (0.27.6) from the harness-ops Hub data tool hd_registry.py, source sha256 86a1fd812e2596992a44d1a9c60d8fb8bc75ae1c3aa3cea306415eaf87e330a8. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release. One edit: the default HARNESS_HOME path is removed.
"""hd_registry: reads the Hub data registry (hub_data/collections.json) and answers who may read or write a collection
(spec 2026-12-08_data-tool-spec.md rules 1, 9, 10). Depends on: stdlib; the harness CLI (read-only `whoami`) to resolve an agent id.
Interface: load(path) -> Registry; Registry.get(name) -> row or None; .may_read(name, role); .may_write(name, role);
.script_may_write(script, name); .main(name) -> "cloud" | "local"; role_of(agent_id, run=None) -> role or None.
Writers: an empty list means the owner plus secretary and envoy (provisional rows); readers: empty means any role.
HUBDATA_SCRIPT (see hubdata.py) is a mistake guard confined to script_writers, not a security boundary (critic m-cba08f9013bb)."""
import json, os, re, subprocess, sys

NAME = re.compile(r"^[a-z_]{1,40}$")
ADMINS = ("secretary", "envoy")
REGISTRY_WRITERS = ("guru", "secretary", "envoy")
HARNESS = os.path.join(os.environ.get("HARNESS_HOME", ""), "_harness", "bin", "harness.py")


class Registry:
    def __init__(self, doc):
        self.doc = doc
        self.rows = {c.get("name"): c for c in doc.get("collections", []) if isinstance(c, dict)}

    def get(self, name):
        return self.rows.get(name) if isinstance(name, str) and NAME.match(name) else None

    def may_read(self, name, role):
        r = self.get(name)
        return bool(r) and (not r.get("readers") or role in r["readers"] or role in ADMINS or role == r.get("owner"))

    def may_write(self, name, role):
        r = self.get(name)
        if not r or not role:
            return False
        w = r.get("writers") or []
        return role in w if w else role in ADMINS or (bool(r.get("owner")) and role == r.get("owner"))

    def script_may_write(self, script, name):
        return bool(self.get(name)) and name in ((self.doc.get("script_writers") or {}).get(script) or [])

    def main(self, name):
        return (self.get(name) or {}).get("main", "cloud")


def load(path):
    with open(path, encoding="utf-8") as fh:
        return Registry(json.load(fh))


def role_of(agent_id, run=None):
    """Role of a registered harness agent, from `harness.py whoami` (read-only); None when unknown."""
    if not isinstance(agent_id, str) or not re.match(r"^[0-9a-f]{8}$", agent_id):
        return None
    try:
        out = (run or (lambda a: subprocess.run([sys.executable, "-B", HARNESS, "whoami", "--agent", a],
                                                capture_output=True, text=True, timeout=30).stdout))(agent_id)
    except (OSError, subprocess.SubprocessError):
        return None
    # whoami shows the CURRENT holder: a superseded id prints its successor's id and a retired one prints no role, so requiring the
    # asked id followed by a role refuses both (checked 12-08 on f394d17e retired, 602ae2af superseded).
    m = re.search(r"#%s · ([a-z][a-z-]{1,40})\b" % agent_id, out or "")
    return m.group(1) if m else None
