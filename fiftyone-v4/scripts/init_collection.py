"""Create the Qdrant multi-vector (late-interaction / MaxSim) collection."""
import argparse

import v4_common as C
from qdrant_client import models


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", default=C.COLLECTION)
    ap.add_argument("--recreate", action="store_true",
                    help="DELETE and recreate the collection (loses all vectors)")
    args = ap.parse_args()

    cl = C.qdrant_client()
    exists = cl.collection_exists(args.collection)

    if exists and not args.recreate:
        info = cl.get_collection(args.collection)
        C.log("collection %r already exists (points=%s)"
              % (args.collection, info.points_count))
        C.log("vectors config: %s" % info.config.params.vectors)
        return

    if exists and args.recreate:
        C.log("deleting existing collection %r" % args.collection)
        cl.delete_collection(args.collection)

    cl.create_collection(
        collection_name=args.collection,
        vectors_config={
            C.VECTOR_NAME: models.VectorParams(
                size=C.SUB_DIM,                       # 128-d sub-vectors
                distance=models.Distance.COSINE,
                datatype=models.Datatype.FLOAT16,     # halves storage, keeps E: small
                on_disk=True,
                multivector_config=models.MultiVectorConfig(
                    comparator=models.MultiVectorComparator.MAX_SIM
                ),
            )
        },
        optimizers_config=models.OptimizersConfigDiff(
            default_segment_number=2,
            # Every search here runs exact=True (filtered HNSW traversal drops
            # most of a small candidate set), so the HNSW index is never read -
            # but building it over ~1.3M multi-vectors pegs every core for an
            # hour after a bulk payload write. 0 disables the build entirely.
            indexing_threshold=0,
            max_optimization_threads=2,
        ),
    )
    # payload indexes so we can filter/lookup by FiftyOne identity
    cl.create_payload_index(args.collection, "sample_id",
                            field_schema=models.PayloadSchemaType.KEYWORD)
    cl.create_payload_index(args.collection, "filepath",
                            field_schema=models.PayloadSchemaType.KEYWORD)

    info = cl.get_collection(args.collection)
    C.log("created %r" % args.collection)
    C.log("vectors config: %s" % info.config.params.vectors)


if __name__ == "__main__":
    main()
