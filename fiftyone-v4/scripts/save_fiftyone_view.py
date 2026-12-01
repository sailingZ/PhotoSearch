"""Save an ordered FiftyOne view from a list of sample ids (V2 venv python).

Called as a subprocess by the V4 web app so the two virtualenvs stay separate.
Reads a JSON payload {"name": ..., "sample_ids": [...], "description": ...} on stdin.
Attaches to the already-running mongod so the UI does not need to be stopped.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_samples import find_running_mongo_port  # noqa: E402
import paths as _P  # noqa: E402  (export_samples put tools\ on sys.path)

FO_ROOT = _P.FO_ROOT


def main():
    payload = json.load(sys.stdin)
    os.environ.setdefault("FIFTYONE_CONFIG_PATH", os.path.join(FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port

    import fiftyone as fo

    ds = fo.load_dataset(payload.get("dataset", "product-photography"))
    name = payload.get("name", "jina_v4_search")
    view = ds.select(payload["sample_ids"], ordered=True)

    if ds.has_saved_view(name):
        ds.delete_saved_view(name)
    ds.save_view(name, view, description=payload.get("description", ""),
                 color="#FF6D04")
    print(json.dumps({"ok": True, "view": name, "count": len(payload["sample_ids"])}))


if __name__ == "__main__":
    main()
