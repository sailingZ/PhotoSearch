"""Prove the collection really stores one 128-d matrix per image, MaxSim enabled."""
import argparse

import v4_common as C


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", default=C.COLLECTION)
    args = ap.parse_args()

    cl = C.qdrant_client()
    info = cl.get_collection(args.collection)
    vp = info.config.params.vectors[C.VECTOR_NAME]
    C.log("collection      : %s" % args.collection)
    C.log("points          : %s" % info.points_count)
    C.log("sub-vector size : %s" % vp.size)
    C.log("distance        : %s" % vp.distance)
    C.log("multivector cfg : %s" % vp.multivector_config)
    assert vp.size == 128, "sub-vector dim must be 128"
    assert vp.multivector_config is not None and \
        vp.multivector_config.comparator.value == "max_sim", "MAX_SIM not enabled"

    pts, _ = cl.scroll(args.collection, limit=1, with_payload=True,
                       with_vectors=True)
    if not pts:
        C.log("collection is empty")
        return
    p = pts[0]
    mv = p.vector[C.VECTOR_NAME]
    C.log("--- one stored point ---")
    C.log("id        : %s" % p.id)
    C.log("payload   : sample_id=%s filepath=%s"
          % (p.payload.get("sample_id"), p.payload.get("filepath")))
    C.log("stored as : %d vectors x %d dims (NOT pooled)"
          % (len(mv), len(mv[0])))
    C.log("first vec : %s ..." % [round(x, 4) for x in mv[0][:6]])
    C.log("last  vec : %s ..." % [round(x, 4) for x in mv[-1][:6]])
    assert len(mv) > 1 and len(mv[0]) == 128


if __name__ == "__main__":
    main()
