"""Text -> image search over the Jina-v4 multi-vector collection using MaxSim.

The query text is encoded with return_multivector=True and Jina's retrieval
`query` prompt, then handed to Qdrant as a matrix; Qdrant scores every candidate
with late interaction (MaxSim). Results come back in Qdrant order and are mapped
straight back to FiftyOne sample ids.
"""
import argparse
import json

import v4_common as C


def search(cl, model, text, limit=20, collection=C.COLLECTION, oversampling=None):
    q = C.encode_query_multivector(model, text)
    hits = cl.query_points(
        collection_name=collection,
        query=q.tolist(),          # list[list[float]] -> late interaction
        using=C.VECTOR_NAME,
        limit=limit,
        with_payload=True,
    ).points
    return q, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="+")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--collection", default=C.COLLECTION)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    text = " ".join(args.query)
    cl = C.qdrant_client()
    model = C.load_model()
    q, hits = search(cl, model, text, args.limit, args.collection)

    if args.json:
        print(json.dumps([{"rank": i + 1, "score": h.score,
                           "sample_id": h.payload["sample_id"],
                           "filepath": h.payload["filepath"]}
                          for i, h in enumerate(hits)], ensure_ascii=False, indent=1))
        return

    C.log("query %r -> %d query vectors x %d dims (MaxSim)" % (text, q.shape[0], q.shape[1]))
    for i, h in enumerate(hits, 1):
        C.log("%2d. %.4f  %s  sample_id=%s"
              % (i, h.score, h.payload["filename"], h.payload["sample_id"]))


if __name__ == "__main__":
    main()
