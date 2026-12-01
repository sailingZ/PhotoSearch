"""Write the library's folder layout into the Qdrant payload.

Mirrors the `category` / `subcategory` fields the FiftyOne sidebar filters on, so
the V4 search UI can scope a MaxSim search to one folder. Derived from the
payload's own `filepath`, so no images are read and no vectors are touched -
this is a payload-only update over ~3k points and takes seconds.

Also creates keyword payload indexes on both keys; without them Qdrant scans the
whole collection for every filtered search.

Resumable: points that already carry `category` are skipped unless --overwrite.
Run with the V4 venv python.

    & "<ROOT>\\fiftyone-v4\\venv\\Scripts\\python.exe" folders_to_qdrant.py
"""
import argparse
import os
import time
from collections import Counter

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


import v4_common as C

LIBRARY_ROOT = _P.library_dir()
BATCH = 200


def split_folders(filepath, root):
    """-> (category, subcategory) for a filepath under root."""
    try:
        rel = os.path.relpath(filepath, root)
    except ValueError:  # different drive
        return None, None
    if rel.startswith(".."):
        return None, None
    parts = rel.replace("\\", "/").split("/")[:-1]  # drop the filename
    if not parts:
        return None, None
    return parts[0], (parts[1] if len(parts) > 1 else None)


def main():
    from qdrant_client import models

    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=LIBRARY_ROOT)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()

    cl = C.qdrant_client()

    for field in ("category", "subcategory"):
        try:
            cl.create_payload_index(
                collection_name=C.COLLECTION,
                field_name=field,
                field_schema=models.PayloadSchemaType.KEYWORD,
                wait=True,
            )
            C.log("created keyword index on %s" % field)
        except Exception as e:  # noqa: BLE001 - already exists is fine
            C.log("index on %s: %r" % (field, e))

    todo, skipped, outside = [], 0, 0
    offset = None
    while True:
        pts, offset = cl.scroll(C.COLLECTION, limit=512, offset=offset,
                                with_payload=True, with_vectors=False)
        for p in pts:
            if not args.overwrite and p.payload.get("category") is not None:
                skipped += 1
                continue
            category, subcategory = split_folders(p.payload["filepath"], args.root)
            if category is None:
                outside += 1
                continue
            todo.append((p.id, category, subcategory))
        if offset is None:
            break

    C.log("%d points to tag, %d already done, %d outside %s"
          % (len(todo), skipped, outside, args.root))
    if not todo:
        return

    t0 = time.time()
    batch = []
    counts = Counter()
    for i, (pid, category, subcategory) in enumerate(todo, 1):
        counts[category] += 1
        payload = {"category": category}
        if subcategory:
            payload["subcategory"] = subcategory
        batch.append(models.SetPayloadOperation(
            set_payload=models.SetPayload(payload=payload, points=[pid])))
        if len(batch) >= BATCH or i == len(todo):
            # One request per batch - same reason as color_to_qdrant.py: many
            # tiny updates churn segments and wake the HNSW optimizer for an
            # index no search here uses (every query runs exact=True).
            cl.batch_update_points(C.COLLECTION, update_operations=batch,
                                   wait=True)
            C.log("%d/%d" % (i, len(todo)))
            batch = []

    C.log("done in %.1fs" % (time.time() - t0))
    for category, n in counts.most_common():
        C.log("  %-24s %d" % (category, n))


if __name__ == "__main__":
    main()
