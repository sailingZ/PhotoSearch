"""Scan the image library and add anything new to the FiftyOne dataset.

This is step 1 of building a library. It only touches FiftyOne; the vectors are
produced afterwards by fiftyone-v4\\scripts\\index_images.py, which reads the
samples.json that export_samples.py writes. Keeping the two apart is what makes
the whole thing resumable -- importing 20k images is seconds, indexing them is
hours.

Attaches to an already-running mongod when there is one. Starting a second
mongod against the same database_dir is how a dataset loses its samples, so the
discovery in export_samples.py refuses to guess.

Run with the FiftyOne venv python.
"""

import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

sys.path.insert(0, os.path.join(P.V4_ROOT, "scripts"))
from export_samples import find_running_mongo_port  # noqa: E402

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif", ".jfif"}
WEBP_EXTS = {".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
# Windows/macOS directory metadata that would otherwise be reported as skipped
# images every single scan.
JUNK_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}

WEBP_BACKUP_DIRNAME = "_原始webp"


def scan(library):
    """Return (images, webps, videos, junk_count)."""
    images, webps, videos, junk = [], [], [], 0
    for root, dirs, files in os.walk(library):
        # never descend into our own webp backup folder
        dirs[:] = [d for d in dirs if d != WEBP_BACKUP_DIRNAME]
        for f in files:
            low = f.lower()
            if low in JUNK_NAMES:
                junk += 1
                continue
            ext = os.path.splitext(low)[1]
            full = os.path.join(root, f)
            if ext in IMAGE_EXTS:
                images.append(full)
            elif ext in WEBP_EXTS:
                webps.append(full)
            elif ext in VIDEO_EXTS:
                videos.append(full)
    return images, webps, videos, junk


def convert_webp(path, library):
    """Convert one .webp to .png beside it, moving the original to a backup dir.

    FiftyOne's grid does not render webp reliably, so the library this package
    came from kept a converted copy and archived the originals rather than
    deleting them. Same approach here: nothing the user put in is thrown away.

    Returns the new path, or None if the file could not be read at all.
    """
    from PIL import Image

    png = os.path.splitext(path)[0] + ".png"
    if os.path.exists(png):
        return png
    try:
        with Image.open(path) as im:
            im.convert("RGB").save(png, "PNG")
    except Exception as e:  # noqa: BLE001
        print("    转换失败 %s: %s" % (os.path.basename(path), e))
        return None

    backup = os.path.join(library, WEBP_BACKUP_DIRNAME)
    os.makedirs(backup, exist_ok=True)
    try:
        shutil.move(path, os.path.join(backup, os.path.basename(path)))
    except Exception:  # noqa: BLE001
        pass          # a failed archive must not lose the converted result
    return png


def readable(path):
    """Cheap integrity check. A truncated file would fail mid-index otherwise."""
    from PIL import Image

    try:
        with Image.open(path) as im:
            im.verify()
        return True
    except Exception:  # noqa: BLE001
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", default=None, help="默认取 library.txt")
    ap.add_argument("--dataset", default=P.FO_DATASET)
    ap.add_argument("--no-webp-convert", action="store_true",
                    help="不转换 webp（FiftyOne 网格可能无法显示）")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写入")
    args = ap.parse_args()

    library = args.library or P.library_dir()
    if not os.path.isdir(library):
        print("图库目录不存在: %s" % library)
        return 1

    print("图库: %s" % library)
    images, webps, videos, junk = scan(library)
    print("扫描到: %d 张图, %d 个 webp, %d 个视频%s"
          % (len(images), len(webps), len(videos),
             "，忽略 %d 个系统文件" % junk if junk else ""))
    if videos:
        print("  视频不会被索引（本系统只检索静态图）")

    if webps and not args.no_webp_convert and not args.dry_run:
        print("转换 %d 个 webp -> png（原文件移入 %s）..."
              % (len(webps), WEBP_BACKUP_DIRNAME))
        for w in webps:
            new = convert_webp(w, library)
            if new:
                images.append(new)
    elif webps:
        print("  跳过 webp 转换（%d 个）" % len(webps))

    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(P.FO_ROOT, "config.json"))
    port = find_running_mongo_port()
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port
        print("已连接到运行中的数据库 (端口 %d)" % port)

    import fiftyone as fo

    if args.dataset in fo.list_datasets():
        ds = fo.load_dataset(args.dataset)
    else:
        ds = fo.Dataset(args.dataset)
        ds.persistent = True
        print("已创建图库 %r" % args.dataset)

    known = {os.path.normcase(os.path.abspath(p)) for p in ds.values("filepath")}
    new = [p for p in images
           if os.path.normcase(os.path.abspath(p)) not in known]
    print("已在库中: %d 张，新增: %d 张" % (len(known), len(new)))

    if not new:
        print("没有需要导入的图片。")
        return 0
    if args.dry_run:
        for p in new[:20]:
            print("  + %s" % p)
        if len(new) > 20:
            print("  ... 共 %d 张" % len(new))
        return 0

    print("校验文件完整性...")
    good, bad = [], []
    for p in new:
        (good if readable(p) else bad).append(p)
    for p in bad:
        print("  损坏或无法读取，跳过: %s" % p)

    if not good:
        print("没有可导入的有效图片。")
        return 1

    print("导入 %d 张..." % len(good))
    # add_samples batches internally; building the list first keeps the progress
    # output honest about what is actually being written.
    ds.add_samples([fo.Sample(filepath=p) for p in good])
    ds.save()

    print()
    print("导入完成。图库现有 %d 张。" % len(ds))
    if bad:
        print("%d 张因文件损坏被跳过。" % len(bad))
    print("下一步：建立索引（没有索引的图片能浏览但搜不到）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
