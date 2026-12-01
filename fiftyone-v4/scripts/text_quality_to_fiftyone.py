"""Score how much searchable information each filename actually carries.

The 5152 search now uses filename text as evidence, but only *specific* wording
counts: grams above SPECIFIC_IDF, i.e. rarer than ~5% of the library. Boilerplate
(产品 59%, 摄影 51%, 通过 46%) and web-scrape debris (3000x2400, format-webp,
cache-buster hashes) contribute nothing, so a name like `产品摄影-光影-通过_1`
is worth exactly as much as `0F8A0516.jpg` - nothing.

Writes two fields so the App sidebar can show which is which:

    text_info     int, how many specific grams the filename carries
    text_quality  无 / 弱 / 中 / 强 - the same thing bucketed, for ticking

Renaming a file changes its path, so re-import and re-index afterwards if you act
on this. Run with the V2 venv python.
"""
import argparse
import math
import os
import re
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

# Kept in sync with webapp.py deliberately - this script answers "what will the
# search see?", so it has to tokenise exactly the way the search does.
CJK = re.compile(r"[\u4e00-\u9fff]")
NOISE = re.compile(r"通过|未通过|待定|副本|参考|\bcopy\b", re.I)
SEP = re.compile(r"[-_.·、,，\s]+")
JUNK_LATIN = re.compile(r"^(?:\d|.*\d.*\d|format|webp|width|scaled|banner|jpg|png|"
                        r"jpeg|img|image|photo|pin|shop|collection)$", re.I)
SPECIFIC_IDF = 3.0


def bigrams(s):
    s = SEP.sub(" ", NOISE.sub(" ", s.lower()))
    out = set()
    for chunk in s.split():
        if CJK.search(chunk):
            if len(chunk) == 1:
                out.add(chunk)
            out.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
        elif 2 < len(chunk) <= 20 and not JUNK_LATIN.match(chunk):
            out.add(chunk)
    return out


def bucket(n):
    if n == 0:
        return "无"
    if n <= 2:
        return "弱"
    if n <= 6:
        return "中"
    return "强"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="product-photography")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list-empty", type=int, default=0,
                    help="print this many filenames that carry no information")
    args = ap.parse_args()

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port

    import fiftyone as fo

    ds = fo.load_dataset(args.dataset)
    filepaths = ds.values("filepath")

    stems = [os.path.splitext(os.path.basename(p))[0] for p in filepaths]
    grams = [bigrams(s) for s in stems]

    df = Counter()
    for g in grams:
        df.update(g)
    n = max(len(grams), 1)
    idf = {g: math.log(1.0 + n / (1.0 + c)) for g, c in df.items()}

    info = [sum(1 for x in g if idf.get(x, 0) >= SPECIFIC_IDF) for g in grams]
    buckets = [bucket(i) for i in info]

    counts = Counter(buckets)
    print("%d 张" % len(info))
    for b in ("强", "中", "弱", "无"):
        print("  %-3s %5d  %4.1f%%" % (b, counts[b], counts[b] * 100.0 / len(info)))

    if args.list_empty:
        print("\n没有效信息的文件名（前 %d 个）:" % args.list_empty)
        shown = 0
        for stem, i in zip(stems, info):
            if i == 0:
                print("  %s" % stem[:70])
                shown += 1
                if shown >= args.list_empty:
                    break

    if args.dry_run:
        print("\ndry run - nothing written")
        return

    for name, ftype in (("text_info", fo.IntField), ("text_quality", fo.StringField)):
        if not ds.has_field(name):
            ds.add_sample_field(name, ftype)
    ds.set_values("text_info", info)
    ds.set_values("text_quality", buckets)
    ds.save()
    print("\nwrote text_info / text_quality - refresh the App")


if __name__ == "__main__":
    main()
