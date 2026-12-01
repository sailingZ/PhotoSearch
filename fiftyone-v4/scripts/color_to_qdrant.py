"""Write per-image colour statistics straight into the Qdrant payload.

This is the FiftyOne-free replacement for `compute_color_stats.py`. That script
put `saturation` / `brightness` / `colorfulness` on the FiftyOne samples, which
meant the gallery's sidebar carried three non-native fields. The V4 search UI
now owns tonality filtering, so the numbers belong next to the vectors instead.

Embeddings are unreliable for *global* attributes like palette saturation (see
the MaxSim limitation in the README), so these are measured, not inferred.

Resumable: points that already carry `saturation` are skipped unless
--overwrite. Run with the V4 venv python.

    & "<ROOT>\\fiftyone-v4\\venv\\Scripts\\python.exe" color_to_qdrant.py
"""
import argparse
import time

import v4_common as C

BATCH = 200


def stats(path, size=160):
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size))
        px = list(im.getdata())
        n = len(px)
        hsv = im.convert("HSV")
        _, s, v = hsv.split()
        sat = sum(s.getdata()) / n
        bri = sum(v.getdata()) / n

        # The mean is the wrong statistic for "is this vivid". A white-background
        # product shot with a few saturated objects reads as vivid to a human but
        # its mean saturation is dragged to the floor by all the white: measured
        # on the gold set, a shot everyone calls 高饱和 scored 37.0 and one
        # everyone calls 低饱和 scored 36.6. The 90th percentile separates them
        # cleanly (186 vs 76) because it asks whether strongly coloured regions
        # exist at all, which is what the eye is actually reporting.
        sdata = sorted(s.getdata())
        sat_p90 = float(sdata[int(len(sdata) * 0.90)])
        vivid = sum(1 for x in sdata if x >= 128) * 100.0 / n

        # Hasler-Susstrunk colorfulness
        rg = [abs(r - g) for r, g, _ in px]
        yb = [abs(0.5 * (r + g) - b) for r, g, b in px]
        mrg = sum(rg) / n
        myb = sum(yb) / n
        srg = (sum((x - mrg) ** 2 for x in rg) / n) ** 0.5
        syb = (sum((x - myb) ** 2 for x in yb) / n) ** 0.5
        cf = (srg ** 2 + syb ** 2) ** 0.5 + 0.3 * (mrg ** 2 + myb ** 2) ** 0.5

    return float(sat), float(bri), float(cf), sat_p90, float(vivid)


def main():
    from qdrant_client import models

    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--limit", type=int, default=0,
                    help="only process the first N points (for testing)")
    args = ap.parse_args()

    cl = C.qdrant_client()
    todo, skipped = [], 0
    offset = None
    while True:
        pts, offset = cl.scroll(C.COLLECTION, limit=512, offset=offset,
                                with_payload=True, with_vectors=False)
        for p in pts:
            if not args.overwrite and p.payload.get("sat_p90") is not None:
                skipped += 1
                continue
            todo.append((p.id, p.payload["filepath"]))
        if offset is None:
            break

    if args.limit:
        todo = todo[:args.limit]
    C.log("%d points to compute, %d already done" % (len(todo), skipped))
    t0 = time.time()
    batch, failed = [], 0
    for i, (pid, path) in enumerate(todo, 1):
        try:
            sat, bri, cf, sat_p90, vivid = stats(path)
        except Exception as e:  # noqa: BLE001
            failed += 1
            C.log("FAILED %s: %r" % (path, e))
            continue
        batch.append(models.SetPayloadOperation(set_payload=models.SetPayload(
            payload={"saturation": sat, "brightness": bri, "colorfulness": cf,
                     "sat_p90": sat_p90, "vivid_pct": vivid},
            points=[pid])))
        if len(batch) >= BATCH or i == len(todo):
            # One request per batch. Sending these one point at a time churns
            # segments hard enough that the optimizer starts rebuilding HNSW
            # over ~1.3M multi-vectors - an index nothing here queries, since
            # every search runs exact=True. See `indexing_threshold: 0`.
            cl.batch_update_points(C.COLLECTION, update_operations=batch,
                                   wait=False)
            C.log("%d/%d (%.1f/s)" % (i, len(todo), i / (time.time() - t0)))
            batch = []

    C.log("done in %.1fs, %d failed" % (time.time() - t0, failed))


if __name__ == "__main__":
    main()
