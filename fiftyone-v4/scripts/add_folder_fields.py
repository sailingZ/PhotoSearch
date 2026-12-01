"""Derive folder fields from filepath so the App sidebar can filter by folder.

The sidebar's `filepath` entry is a plain string field - it only offers substring
matching, not a folder tree. Categorical string fields, on the other hand, render
as a value list you can tick, so this script materialises the library's directory
layout into two fields:

    category     top-level folder       e.g. "04-产品摄影"
    subcategory  second-level folder    e.g. "01-构图"

For the subcategory list to narrow to the category you ticked, the App must run
its sidebar aggregations against the *current view*, which means Query Performance
has to be off - see `--write-app-config`. With QP on the sidebar reads dataset-wide
indexes instead, so every category's subfolders stay listed no matter what.

Run with the V2 venv python; attaches to the already-running mongod so the App
does not need to be stopped (refresh the browser afterwards).
"""
import argparse
import io
import json
import os
import sys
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
APP_CONFIG = os.path.join(FO_ROOT, "app-config.json")  # path the launcher sets
LIBRARY_ROOT = _P.library_dir()

SIDEBAR_GROUP = "FOLDERS"
FOLDER_FIELDS = ["category", "subcategory", "text_quality", "text_info"]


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


def write_app_config():
    """Turn Query Performance off by default so the sidebar follows the view."""
    config = {}
    if os.path.isfile(APP_CONFIG):
        with io.open(APP_CONFIG, encoding="utf-8") as f:
            config = json.load(f)
    if config.get("default_query_performance") is False:
        return False
    config["default_query_performance"] = False
    # no BOM - FiftyOne reads this with a plain json.load
    with io.open(APP_CONFIG, "w", encoding="utf-8", newline="\n") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return True


def set_sidebar_group(ds, fo):
    """Put category above subcategory in their own collapsible sidebar group."""
    groups = ds.app_config.sidebar_groups
    if groups is None:
        groups = fo.DatasetAppConfig.default_sidebar_groups(ds)

    for group in groups:
        group.paths = [p for p in group.paths if p not in FOLDER_FIELDS]
    groups = [g for g in groups if g.name != SIDEBAR_GROUP]

    group = fo.core.odm.dataset.SidebarGroupDocument(
        name=SIDEBAR_GROUP, paths=list(FOLDER_FIELDS), expanded=True
    )
    insert_at = next(
        (i + 1 for i, g in enumerate(groups) if g.name == "tags"), 0
    )
    groups.insert(insert_at, group)
    ds.app_config.sidebar_groups = groups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="product-photography")
    ap.add_argument("--root", default=LIBRARY_ROOT,
                    help="library root the folders are relative to")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the counts without writing to the dataset")
    ap.add_argument("--write-app-config", action="store_true",
                    help="also set default_query_performance=false in app-config.json")
    args = ap.parse_args()

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port
        print("attached to running mongod on port %d" % port)

    import fiftyone as fo

    ds = fo.load_dataset(args.dataset)
    filepaths = ds.values("filepath")
    print("%d samples in %s" % (len(filepaths), args.dataset))

    categories, subcategories = [], []
    for fp in filepaths:
        c, s = split_folders(fp, args.root)
        categories.append(c)
        subcategories.append(s)

    outside = sum(1 for c in categories if c is None)
    if outside:
        print("warning: %d samples are not under %s (left empty)"
              % (outside, args.root))

    by_category = {}
    for c, s in zip(categories, subcategories):
        by_category.setdefault(c, Counter())[s] += 1
    for category in sorted(k for k in by_category if k):
        counts = by_category[category]
        print("\n%s  (%d)" % (category, sum(counts.values())))
        for sub, n in counts.most_common():
            print("    %-24s %d" % (sub if sub else "<no subfolder>", n))

    if args.dry_run:
        print("\ndry run - nothing written")
        return

    for name in FOLDER_FIELDS:
        if not ds.has_field(name):
            ds.add_sample_field(name, fo.StringField)

    ds.set_values("category", categories)
    ds.set_values("subcategory", subcategories)

    # `folder` was an earlier flat "category/subcategory" field - drop it
    if ds.has_field("folder"):
        ds.delete_sample_field("folder")
        print("\ndropped the old `folder` field")

    set_sidebar_group(ds, fo)
    ds.save()
    print("wrote category / subcategory")

    if args.write_app_config:
        if write_app_config():
            print("set default_query_performance=false in %s "
                  "- restart the App for it to take effect" % APP_CONFIG)
        else:
            print("app-config.json already has query performance off")
    else:
        print("note: leave Query Performance off (the lightning bolt at the top "
              "of the sidebar) or subcategory will not follow category")


if __name__ == "__main__":
    main()
