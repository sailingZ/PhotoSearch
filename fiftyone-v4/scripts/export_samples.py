"""Export (sample_id, filepath) from the running FiftyOne dataset to JSON.

Read-only. Connects to the *already running* embedded mongod so the FiftyOne UI
does not have to be stopped. Run this with the FiftyOne venv python
(<ROOT>\\fiftyone\\venv\\Scripts\\python.exe), which has fiftyone installed.
"""
import argparse
import json
import os
import re
import subprocess
import sys

# tools\ sits two levels up from fiftyone-v4\scripts\
_TOOLS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import paths as _P  # noqa: E402

V4_ROOT = _P.V4_ROOT
FO_ROOT = _P.FO_ROOT
OUT = _P.SAMPLES_JSON


def _run(cmd, timeout):
    """Run a command and decode bytes defensively.

    `netstat` on a Chinese Windows emits GBK, so a utf-8 text decode raises and
    would make discovery look like "no mongod running" - which then lets
    FiftyOne start a *second* mongod against the same database_dir.
    """
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return p.stdout.decode("utf-8", errors="replace")


def find_running_mongo_port(strict=True):
    """Locate the port of the mongod started by *this install's* FiftyOne app.

    Only mongod processes whose executable lives inside this install tree count.
    Any other MongoDB on the machine -- one shipped with Compass, one belonging
    to a different project, or a second copy of this system -- must be ignored,
    or this process would attach to a stranger's database and look for a
    `product-photography` dataset that is not there.

    Args:
        strict: if one of *our* mongods is running but its port cannot be
            determined, raise instead of returning None. Returning None would
            let the caller boot a competing mongod on the same database
            directory, which is how a dataset loses all its samples.
    """
    pids = set()
    try:
        # Path, not just Id: the filter below is the whole point.
        out = _run(["powershell", "-NoProfile", "-Command",
                    "Get-Process mongod -ErrorAction SilentlyContinue | "
                    "ForEach-Object { \"$($_.Id)|$($_.Path)\" }"], 30)
        ours = os.path.normcase(os.path.abspath(FO_ROOT))
        for line in out.splitlines():
            line = line.strip()
            if "|" not in line:
                continue
            pid, _, path = line.partition("|")
            if not pid.strip().isdigit():
                continue
            if path and os.path.normcase(os.path.abspath(path)).startswith(ours):
                pids.add(pid.strip())
        if not pids:
            return None

        out = _run(["netstat", "-ano"], 60)
        for line in out.splitlines():
            m = re.search(r"127\.0\.0\.1:(\d+)\s+0\.0\.0\.0:0\s+LISTENING\s+(\d+)",
                          line)
            if m and m.group(2) in pids:
                return int(m.group(1))
    except Exception as e:
        if strict and pids:
            raise RuntimeError(
                "A mongod is running (pids %s) but its port could not be "
                "determined (%s). Refusing to continue, because FiftyOne would "
                "start a second mongod on the same database_dir." % (pids, e)
            )
        print("mongo discovery failed:", e, file=sys.stderr)
        return None

    if strict and pids:
        raise RuntimeError(
            "A mongod is running (pids %s) but no matching listening port was "
            "found. Refusing to continue to avoid a second mongod on the same "
            "database_dir." % pids
        )
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="product-photography")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    os.environ.setdefault("FIFTYONE_CONFIG_PATH", os.path.join(FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port
        print("attaching to running mongod on port %d (read-only)" % port)
    else:
        print("no running mongod found; fiftyone will start its own")

    import fiftyone as fo

    ds = fo.load_dataset(args.dataset)
    rows = []
    for sid, fp in zip(ds.values("id"), ds.values("filepath")):
        rows.append({"sample_id": str(sid), "filepath": fp})

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print("exported %d samples -> %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
