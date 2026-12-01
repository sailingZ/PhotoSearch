"""Download optional Qwen3-VL weights with resumable curl transfers."""
import json
import os
import subprocess
import sys
import time
import urllib.request

# Package build: the install root comes from tools\paths.py rather than being
# hard-coded, so the tree can be moved to any drive. If the development copy of
# this script changes, regenerate this one - copy-static.ps1 fails the build if
# any staged script still mentions a build-machine path.
import sys as _sys
_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "tools")
if _TOOLS not in _sys.path:
    _sys.path.insert(0, _TOOLS)
import paths as _P  # noqa: E402


REPO = "Qwen/Qwen3-VL-8B-Instruct"
DEST = os.path.join(_P.FO_ROOT, "data", "models", "qwen3_vl_8b")

BASE = "https://huggingface.co/%s/resolve/main/" % REPO
SKIP_EXT = (".gguf", ".pth", ".msgpack", ".h5")


def api(url):
    req = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    proxy = urllib.request.ProxyHandler()
    opener = urllib.request.build_opener(proxy)
    with opener.open(req, timeout=60) as r:
        return json.load(r)


def curl(url, dest):
    cmd = ["curl.exe", "--fail", "-L", "-C", "-",
           "--retry", "8", "--retry-delay", "5", "--retry-all-errors",
           "--connect-timeout", "30", "--max-time", "7200",
           "-H", "Accept-Encoding: identity",
           "--progress-bar", "-o", dest, url]
    return subprocess.call(cmd)


def main():
    meta = api("https://huggingface.co/api/models/%s?blobs=true" % REPO)
    files = [(f["rfilename"], f.get("size") or 0) for f in meta["siblings"]
             if not f["rfilename"].endswith(SKIP_EXT)]
    total = sum(s for _, s in files)
    print("%d files, %.2f GB -> %s" % (len(files), total / 1e9, DEST), flush=True)

    t0 = time.time()
    for name, size in files:
        dest = os.path.join(DEST, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and size and os.path.getsize(dest) == size:
            print("  skip %s" % name, flush=True)
            continue
        print("  get  %s (%.2f GB)" % (name, size / 1e9), flush=True)
        rc = curl(BASE + name, dest)
        if rc != 0:
            print("curl failed on %s (rc=%d)" % (name, rc), flush=True)
            return 1
        if size and os.path.getsize(dest) != size:
            print("size mismatch on %s: %d != %d"
                  % (name, os.path.getsize(dest), size), flush=True)
            return 1

    with open(os.path.join(DEST, ".download-complete"), "w", encoding="utf-8") as marker:
        marker.write(meta["sha"])
    got = sum(os.path.getsize(os.path.join(r, f))
              for r, _, fs in os.walk(DEST) for f in fs)
    print("done in %.1f min, %.2f GB" % ((time.time() - t0) / 60, got / 1e9),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
