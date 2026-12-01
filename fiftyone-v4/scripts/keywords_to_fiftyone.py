"""Copy the generated keywords from the Qdrant payload into FiftyOne.

Qdrant is where the tagging run writes, because that is where the search reads.
The App needs them as a sample field to render a tickable list in the sidebar, so
this mirrors them across. Run after keywords_from_images.py.

`keywords` is a ListField(StringField), which the sidebar shows as values with
counts. `keyword_count` is there so you can find the images the model had little
to say about. Run with the V2 venv python.
"""
import argparse
import json
import os
import sys
import urllib.request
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


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_samples import find_running_mongo_port  # noqa: E402

FO_ROOT = _P.FO_ROOT
QDRANT_URL = _P.QDRANT_URL
COLLECTION = _P.COLLECTION
SIDEBAR_GROUP = "KEYWORDS"


def scroll_qdrant():
    """Read the payloads over plain REST.

    This script runs in the *V2* venv, which has FiftyOne but deliberately not
    qdrant_client - the two environments are kept apart because their transformers
    pins conflict. Qdrant's REST API needs nothing but urllib, so the split costs
    nothing here.
    """
    by_sample, offset = {}, None
    while True:
        body = {"limit": 1024, "with_payload": ["sample_id", "keywords"],
                "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        req = urllib.request.Request(
            "%s/collections/%s/points/scroll" % (QDRANT_URL, COLLECTION),
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.load(r)["result"]
        for p in res["points"]:
            by_sample[p["payload"]["sample_id"]] = p["payload"].get("keywords") or []
        offset = res.get("next_page_offset")
        if offset is None:
            return by_sample


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="product-photography")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    by_sample = scroll_qdrant()
    tagged = sum(1 for v in by_sample.values() if v)
    print("Qdrant: %d 个点，其中 %d 张有关键词" % (len(by_sample), tagged))

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port

    import fiftyone as fo

    ds = fo.load_dataset(args.dataset)
    ids = ds.values("id")
    keywords = [by_sample.get(i, []) for i in ids]
    counts = [len(k) for k in keywords]

    missing = sum(1 for k in keywords if not k)
    print("FiftyOne: %d 张，其中 %d 张没有对应的关键词" % (len(ids), missing))
    df = Counter(w for k in keywords for w in set(k))
    print("词表 %d 个词，最常见: %s" % (
        len(df), "、".join("%s(%d)" % (w, c) for w, c in df.most_common(6))))

    if args.dry_run:
        print("dry run - nothing written")
        return

    if not ds.has_field("keywords"):
        ds.add_sample_field("keywords", fo.ListField,
                            subfield=fo.StringField)
    if not ds.has_field("keyword_count"):
        ds.add_sample_field("keyword_count", fo.IntField)
    ds.set_values("keywords", keywords)
    ds.set_values("keyword_count", counts)

    groups = ds.app_config.sidebar_groups
    if groups is None:
        groups = fo.DatasetAppConfig.default_sidebar_groups(ds)
    for g in groups:
        g.paths = [p for p in g.paths if p not in ("keywords", "keyword_count")]
    groups = [g for g in groups if g.name != SIDEBAR_GROUP]
    at = next((i + 1 for i, g in enumerate(groups) if g.name == "tags"), 0)
    groups.insert(at, fo.core.odm.dataset.SidebarGroupDocument(
        name=SIDEBAR_GROUP, paths=["keywords", "keyword_count"], expanded=True))
    ds.app_config.sidebar_groups = groups
    ds.save()
    print("已写入 keywords / keyword_count，刷新 App 即可在侧栏 KEYWORDS 组里勾选")


if __name__ == "__main__":
    main()
