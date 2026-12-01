"""Register the `jina_v4_maxsim` brain run so FiftyOne's magnifier uses MaxSim.

Run with the FiftyOne venv python. This creates the run *without* computing or
storing any embeddings in FiftyOne - the vectors live in Qdrant.

Optional: without this run the App's magnifier simply does nothing and all
search happens on the :5152 page. Registering it needs the search service up,
because the backend is an HTTP client for it.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_samples import find_running_mongo_port  # noqa: E402
import paths as _P  # noqa: E402  (export_samples put tools\ on sys.path)

FO_ROOT = _P.FO_ROOT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="product-photography")
    ap.add_argument("--brain-key", default="jina_v4_maxsim")
    ap.add_argument("--service-url", default="http://127.0.0.1:5152")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(FO_ROOT, "config.json"))
    os.environ.setdefault("FIFTYONE_BRAIN_CONFIG_PATH",
                          os.path.join(FO_ROOT, "brain-config.json"))
    backends = os.path.join(FO_ROOT, "brain_backends")
    sys.path.insert(0, backends)
    os.environ["PYTHONPATH"] = backends + os.pathsep + os.environ.get("PYTHONPATH", "")

    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port
        print("attached to running mongod on port %d" % port)

    import fiftyone as fo
    import fiftyone.brain.config as fobc

    print("registered similarity backends:",
          sorted(fobc.load_brain_config().similarity_backends))

    from jina_v4_maxsim import JinaV4MaxSimSimilarityConfig

    ds = fo.load_dataset(args.dataset)
    if ds.has_brain_run(args.brain_key):
        if not args.overwrite:
            print("brain run %r already exists; pass --overwrite to replace"
                  % args.brain_key)
            return
        ds.delete_brain_run(args.brain_key)

    config = JinaV4MaxSimSimilarityConfig(
        service_url=args.service_url,
        supports_prompts=True,
    )
    method = config.build()
    method.ensure_requirements()
    method.register_run(ds, args.brain_key, overwrite=False)
    results = method.initialize(ds, args.brain_key)
    method.save_run_results(ds, args.brain_key, results)

    info = ds.get_brain_info(args.brain_key)
    print("created brain run %r" % args.brain_key)
    print("  method          :", info.config.method)
    print("  supports_prompts:", info.config.supports_prompts)
    print("  index size      :", results.total_index_size)
    print("  all brain runs  :", ds.list_brain_runs())


if __name__ == "__main__":
    main()
