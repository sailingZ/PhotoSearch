"""Resumable Jina-v4 multi-vector indexer: FiftyOne samples -> Qdrant MaxSim.

- One point per image, holding the full (n_tokens x 128) late-interaction matrix.
  Vectors are NEVER pooled, averaged or flattened.
- Resume: point ids already present in Qdrant are skipped.
- Small batches (default 4) are upserted with wait=True, so a kill loses at most
  one batch.
- Progress/heartbeat is written to state\\progress.json, failures to
  state\\failures.jsonl.
"""
import argparse
import json
import os
import signal
import time
import uuid

import v4_common as C

PROGRESS = os.path.join(C.STATE_DIR, "progress.json")
FAILURES = os.path.join(C.STATE_DIR, "failures.jsonl")
STOPFILE = os.path.join(C.STATE_DIR, "STOP")

_stop = False


def _handle_stop(signum, frame):
    global _stop
    _stop = True
    C.log("stop requested (signal %s); finishing current batch..." % signum)


def point_id(sample_id):
    """Deterministic UUID from a 24-hex FiftyOne ObjectId (reversible)."""
    return str(uuid.UUID(hex=str(sample_id).rjust(24, "0").ljust(32, "0")))


def existing_ids(cl, collection):
    done = set()
    offset = None
    while True:
        pts, offset = cl.scroll(collection, limit=4096, offset=offset,
                                with_payload=False, with_vectors=False)
        done.update(str(p.id) for p in pts)
        if offset is None:
            break
    return done


def write_progress(**kw):
    kw["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = PROGRESS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(kw, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PROGRESS)


def main():
    global _stop
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", default=C.COLLECTION)
    ap.add_argument("--samples", default=C.SAMPLES_JSON)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--max-pixels", type=int, default=602112)
    ap.add_argument("--dtype", default="bfloat16")
    ap.add_argument("--limit", type=int, default=0,
                    help="only index the first N pending images (0 = all)")
    args = ap.parse_args()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    if os.path.exists(STOPFILE):
        os.remove(STOPFILE)   # clear a stale stop request from the previous run

    from qdrant_client import models

    with open(args.samples, encoding="utf-8") as f:
        samples = json.load(f)
    C.log("%d samples in %s" % (len(samples), args.samples))

    cl = C.qdrant_client()
    if not cl.collection_exists(args.collection):
        raise SystemExit("collection %r missing - run init_collection.py first"
                         % args.collection)

    done = existing_ids(cl, args.collection)
    C.log("%d images already indexed -> skipping" % len(done))

    pending = [s for s in samples if point_id(s["sample_id"]) not in done]
    if args.limit:
        pending = pending[: args.limit]
    total = len(pending)
    C.log("%d images pending" % total)
    if not total:
        write_progress(total_samples=len(samples), indexed=len(done), pending=0,
                       status="complete")
        return

    C.log("loading model (dtype=%s, max_pixels=%d)" % (args.dtype, args.max_pixels))
    t0 = time.time()
    model = C.load_model(dtype=args.dtype, max_pixels=args.max_pixels)
    C.log("model ready in %.1fs" % (time.time() - t0))

    ok = fail = 0
    started = time.time()
    batch = []

    def flush():
        nonlocal batch
        if not batch:
            return
        cl.upsert(collection_name=args.collection, points=batch, wait=True)
        batch = []

    for i, s in enumerate(pending, 1):
        if os.path.exists(STOPFILE):
            C.log("STOP file found -> stopping cleanly")
            _stop = True
        if _stop:
            break
        fp = s["filepath"]
        t = time.time()
        try:
            vecs = C.encode_image_multivector(model, fp, max_pixels=args.max_pixels)
            batch.append(models.PointStruct(
                id=point_id(s["sample_id"]),
                vector={C.VECTOR_NAME: vecs.tolist()},
                payload={
                    "sample_id": s["sample_id"],
                    "filepath": fp,
                    "filename": os.path.basename(fp),
                    "n_vectors": int(vecs.shape[0]),
                    "dim": int(vecs.shape[1]),
                },
            ))
            ok += 1
            dt = time.time() - t
            C.log("[%d/%d] ok %.2fs %d x %d  %s"
                  % (i, total, dt, vecs.shape[0], vecs.shape[1], os.path.basename(fp)))
        except Exception as e:  # noqa: BLE001 - keep going, record the failure
            fail += 1
            C.log("[%d/%d] FAIL %s: %s" % (i, total, fp, e))
            with open(FAILURES, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"filepath": fp, "sample_id": s["sample_id"],
                                     "error": repr(e),
                                     "at": time.strftime("%Y-%m-%d %H:%M:%S")},
                                    ensure_ascii=False) + "\n")

        if len(batch) >= args.batch_size:
            flush()
            elapsed = time.time() - started
            rate = elapsed / max(ok + fail, 1)
            write_progress(total_samples=len(samples),
                           indexed=len(done) + ok,
                           pending=total - i,
                           ok_this_run=ok, failed_this_run=fail,
                           elapsed_seconds=round(elapsed, 1),
                           seconds_per_image=round(rate, 2),
                           eta_minutes=round(rate * (total - i) / 60, 1),
                           status="running")

    flush()
    elapsed = time.time() - started
    processed = ok + fail
    write_progress(total_samples=len(samples),
                   indexed=len(done) + ok,
                   pending=total - processed,
                   ok_this_run=ok, failed_this_run=fail,
                   elapsed_seconds=round(elapsed, 1),
                   seconds_per_image=round(elapsed / max(processed, 1), 2),
                   status="stopped" if _stop else "complete")
    C.log("done: ok=%d fail=%d elapsed=%.1fs (%.2fs/img) remaining=%d"
          % (ok, fail, elapsed, elapsed / max(processed, 1), total - processed))


if __name__ == "__main__":
    main()
