"""Move the image library to a new folder without re-indexing.

There are two stores holding absolute paths and both have to be rewritten, or
the system half-works in a way that is hard to read:

  - FiftyOne (mongo) `filepath` -- wrong here and the grid shows broken images
  - Qdrant payload `filepath`   -- wrong here and search still ranks correctly
    but every thumbnail on the :5152 page 404s, because that page serves images
    by reading the payload path off disk (webapp.py, /thumb)

Vectors are untouched: Qdrant point ids come from FiftyOne sample ids, not from
paths, so moving files costs nothing as long as the sample ids stay put.

Qdrant is driven over plain REST so this can run in the FiftyOne venv, which
does not have qdrant_client installed.

Run with the FiftyOne venv python.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

sys.path.insert(0, os.path.join(P.V4_ROOT, "scripts"))
from export_samples import find_running_mongo_port  # noqa: E402


def _post(path, body, timeout=120):
    req = urllib.request.Request(
        P.QDRANT_URL + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def remap(old_path, old_root, new_root):
    """Re-root one absolute path, preserving the sub-folder structure."""
    rel = os.path.relpath(old_path, old_root)
    if rel.startswith(".."):
        return None          # outside the old library; leave it alone
    return os.path.normpath(os.path.join(new_root, rel))


def relocate_qdrant(mapping):
    """Rewrite payload filepaths. mapping: {sample_id: new_path}."""
    try:
        _post("/collections/%s/points/scroll" % P.COLLECTION,
              {"limit": 1, "with_payload": False}, timeout=15)
    except Exception as e:  # noqa: BLE001
        print("Qdrant 不可用，跳过向量库路径更新: %s" % e)
        print("（搜索结果仍然正确，但缩略图会加载失败。稍后重跑本工具即可。）")
        return 0

    updated = 0
    offset = None
    while True:
        body = {"limit": 512, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        res = _post("/collections/%s/points/scroll" % P.COLLECTION, body)["result"]
        points = res.get("points", [])
        if not points:
            break

        # Group by target path so one request can carry many point ids.
        for pt in points:
            sid = (pt.get("payload") or {}).get("sample_id")
            new = mapping.get(sid)
            if not new or (pt.get("payload") or {}).get("filepath") == new:
                continue
            _post("/collections/%s/points/payload?wait=true" % P.COLLECTION,
                  {"payload": {"filepath": new,
                               "filename": os.path.basename(new)},
                   "points": [pt["id"]]})
            updated += 1

        offset = res.get("next_page_offset")
        if offset is None:
            break
        print("  已更新 %d 条向量记录..." % updated, end="\r")

    print("  向量库已更新 %d 条记录。      " % updated)
    return updated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("new_root", help="图库的新位置")
    ap.add_argument("--dataset", default=P.FO_DATASET)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    new_root = os.path.abspath(args.new_root)
    old_root = os.path.abspath(P.library_dir())

    if not os.path.isdir(new_root):
        print("新位置不存在: %s" % new_root)
        return 1
    if os.path.normcase(new_root) == os.path.normcase(old_root):
        print("新位置和当前位置相同，无需迁移。")
        return 0

    print("当前图库: %s" % old_root)
    print("新的图库: %s" % new_root)
    print()

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(P.FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port

    import fiftyone as fo

    if args.dataset not in fo.list_datasets():
        print("图库 %r 不存在，只更新记录的位置。" % args.dataset)
        P.set_library_dir(new_root)
        return 0

    ds = fo.load_dataset(args.dataset)
    ids = ds.values("id")
    old_paths = ds.values("filepath")

    new_paths = []
    mapping = {}
    unchanged = missing = 0
    for sid, p in zip(ids, old_paths):
        np_ = remap(p, old_root, new_root)
        if np_ is None:
            new_paths.append(p)
            unchanged += 1
            continue
        new_paths.append(np_)
        mapping[str(sid)] = np_
        if not os.path.isfile(np_):
            missing += 1

    print("样本总数   : %d" % len(ids))
    print("将被改写   : %d" % len(mapping))
    if unchanged:
        print("不在旧目录 : %d（保持不变）" % unchanged)
    if missing:
        print("新位置缺失 : %d  <-- 请确认文件已经复制过去" % missing)

    if args.dry_run:
        print("\n（试运行，未写入）")
        return 0
    if missing:
        print()
        print("有 %d 个文件在新位置找不到，中止。" % missing)
        print("请先把图片完整复制到新位置，再运行本工具。")
        return 1

    print("\n更新图库记录...")
    ds.set_values("filepath", new_paths)
    ds.save()
    print("  已更新 %d 个样本。" % len(mapping))

    print("更新向量库记录...")
    relocate_qdrant(mapping)

    P.set_library_dir(new_root)
    print("\n迁移完成。图库位置已记录为: %s" % new_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
