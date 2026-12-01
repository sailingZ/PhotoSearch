"""Health / consistency check for the whole stack.

The point of this tool is the FiftyOne <-> Qdrant diff. There are two stores and
only one of them is visible in the App, so the failure that matters most is
silent: images that exist in the gallery but have no vectors are simply never
returned by search, with no error anywhere.

Read-only. Attaches to the running mongod if there is one, and never starts a
second one (a second mongod on the same database_dir is how samples get lost).

Run with the FiftyOne venv python:
    <ROOT>\fiftyone\venv\Scripts\python.exe <ROOT>\tools\health_check.py
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

# Imported, not reimplemented. An earlier copy of this function here drifted out
# of sync with the original and started attaching to *any* mongod on the machine,
# which made this tool compare one install's dataset against another install's
# vector store and report a nonsense diff.
sys.path.insert(0, os.path.join(P.V4_ROOT, "scripts"))
from export_samples import find_running_mongo_port  # noqa: E402

OK, WARN, BAD = "OK", "!!", "XX"
_rows = []

# What counts as an indexable still. .gif and .jfif are here because the real
# library contains both; PIL opens them fine, so excluding them would silently
# under-report. Junk files (Thumbs.db, .DS_Store) are simply not listed.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
              ".gif", ".jfif"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}


def row(status, label, detail=""):
    _rows.append((status, label, detail))


# ---------------------------------------------------------------- checks
def check_layout():
    for label, path in (("fiftyone", P.FO_ROOT), ("fiftyone-v4", P.V4_ROOT),
                        ("qdrant", P.QDRANT_ROOT)):
        row(OK if os.path.isdir(path) else BAD, "目录 " + label, path)
    row(OK if os.path.isfile(P.FO_PYTHON) else BAD, "FiftyOne python", P.FO_PYTHON)
    row(OK if os.path.isfile(P.V4_PYTHON) else BAD, "V4 python", P.V4_PYTHON)
    row(OK if os.path.isdir(P.MODEL_DIR) else BAD, "Jina v4 模型", P.MODEL_DIR)

    lib = P.library_dir()
    if not os.path.isdir(lib):
        row(BAD, "图库目录", "不存在: " + lib)
    else:
        # Count recursively: the library is organised in sub-folders, so a
        # top-level count reads as "0 files" and looks like a fault.
        n = 0
        video = 0
        for _, _, files in os.walk(lib):
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext in IMAGE_EXTS:
                    n += 1
                elif ext in VIDEO_EXTS:
                    video += 1
        row(OK, "图库目录", "%s（%d 张图）" % (lib, n))
        if video:
            # jina v4 indexes stills only, so videos sitting in the library are
            # invisible to search. Worth stating rather than silently ignoring.
            row(WARN, "  视频文件", "%d 个视频不会被索引（本系统只检索静态图）" % video)


def check_ports():
    for label, url in (("FiftyOne :%d" % P.FIFTYONE_PORT,
                        "http://127.0.0.1:%d/" % P.FIFTYONE_PORT),
                       ("检索服务 :%d" % P.SEARCH_PORT,
                        P.SEARCH_URL + "/api/status"),
                       ("Qdrant :%s" % P.QDRANT_URL.rsplit(":", 1)[-1],
                        P.QDRANT_URL + "/healthz")):
        try:
            with urllib.request.urlopen(url, timeout=5):
                row(OK, label, "运行中")
        except Exception:  # noqa: BLE001
            row(WARN, label, "未运行")


def check_gpu():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
             "--format=csv,noheader"],
            capture_output=True, timeout=30).stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError):
        # Narrow on purpose: a bare `except Exception` here once swallowed a
        # NameError in this very function and reported it as "no NVIDIA GPU",
        # which sends anyone debugging it in exactly the wrong direction.
        row(BAD, "NVIDIA 显卡", "未检测到 nvidia-smi（没有 NVIDIA 显卡或驱动未安装）")
        return
    if not out:
        row(BAD, "NVIDIA 显卡", "未检测到")
        return
    name, mem, drv = [x.strip() for x in out.splitlines()[0].split(",")]
    mb = int(re.sub(r"[^0-9]", "", mem) or 0)
    # The model sits at ~8.4 GB resident and peaks near 9.5 GB.
    row(OK if mb >= 11000 else BAD, "显存", "%s / %s" % (name, mem))
    major = int(drv.split(".")[0])
    row(OK if major >= 528 else BAD, "驱动版本", drv + ("" if major >= 528 else " (cu128 需要 >= 528)"))


def check_vcredist():
    """torch's DLLs link against the system MSVC runtime; it is not bundled."""
    dll = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "msvcp140.dll")
    row(OK if os.path.isfile(dll) else BAD, "VC++ 运行库",
        dll if os.path.isfile(dll) else "缺失 msvcp140.dll -- 需安装 vcredist_x64")


def check_qdrant():
    try:
        with urllib.request.urlopen(
                "%s/collections/%s" % (P.QDRANT_URL, P.COLLECTION), timeout=10) as r:
            res = json.load(r)["result"]
    except Exception as e:  # noqa: BLE001
        row(BAD, "Qdrant collection", "读取失败: %s" % e)
        return None

    row(OK if res.get("status") == "green" else WARN, "Qdrant collection",
        "status=%s points=%s" % (res.get("status"), res.get("points_count")))

    # Confirm it is still a MAX_SIM multi-vector collection; a plain single
    # vector collection would silently degrade search quality rather than fail.
    try:
        vectors = res["config"]["params"]["vectors"][P.VECTOR_NAME]
        mv = vectors.get("multivector_config")
        comp = (mv or {}).get("comparator")
        row(OK if comp and "max_sim" in str(comp).lower() else BAD,
            "多向量配置", "dim=%s comparator=%s" % (vectors.get("size"), comp))
    except Exception as e:  # noqa: BLE001
        row(WARN, "多向量配置", "无法读取: %s" % e)

    return res.get("points_count")


def check_dataset(qdrant_points):
    port = find_running_mongo_port()
    os.environ.setdefault("FIFTYONE_CONFIG_PATH",
                          os.path.join(P.FO_ROOT, "config.json"))
    if port:
        os.environ["FIFTYONE_DATABASE_URI"] = "mongodb://127.0.0.1:%d" % port

    try:
        import fiftyone as fo
    except Exception as e:  # noqa: BLE001
        row(BAD, "import fiftyone", str(e)[:120])
        return

    try:
        ds = fo.load_dataset(P.FO_DATASET)
    except Exception as e:  # noqa: BLE001
        row(BAD, "数据集 " + P.FO_DATASET, str(e)[:120])
        return

    n = len(ds)
    row(OK, "数据集", "%s，%d 个样本" % (P.FO_DATASET, n))
    row(OK, "字段", ", ".join(f for f in ds.get_field_schema()
                              if not f.startswith("_")))
    runs = ds.list_brain_runs()
    # No brain run means the App's own magnifier does nothing. That is a valid
    # configuration -- search then lives entirely on :5152 -- so it is a note,
    # not a failure.
    row(OK if runs else WARN, "brain run（App 放大镜）",
        ", ".join(runs) if runs else "无 -- 放大镜不可用，搜索请用 :5152")

    filepaths = ds.values("filepath")

    missing = [p for p in filepaths if not os.path.isfile(p)]
    row(OK if not missing else BAD, "图片文件",
        "全部存在" if not missing else "%d/%d 个 filepath 指向的文件不存在"
        % (len(missing), n))
    if missing:
        row(WARN, "  示例", missing[0])

    lib = os.path.normcase(os.path.abspath(P.library_dir()))
    outside = [p for p in filepaths
               if not os.path.normcase(os.path.abspath(p)).startswith(lib)]
    if outside:
        row(WARN, "图库范围", "%d 个样本的 filepath 不在图库目录下" % len(outside))

    if qdrant_points is not None:
        diff = n - qdrant_points
        row(OK if diff == 0 else BAD, "FiftyOne / Qdrant 一致性",
            "%d / %d，一致" % (n, qdrant_points) if diff == 0
            else "%d / %d，有 %d 张图没有向量（能浏览但搜不到）"
                 % (n, qdrant_points, diff))


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-dataset", action="store_true",
                    help="只做不需要连 mongo 的检查")
    args = ap.parse_args()

    print("安装根目录: %s" % P.ROOT)
    print()

    check_layout()
    check_gpu()
    check_vcredist()
    check_ports()
    points = check_qdrant()
    if not args.skip_dataset:
        check_dataset(points)

    width = max(len(r[1]) for r in _rows)
    for status, label, detail in _rows:
        print("[%s] %-*s %s" % (status, width, label, detail))

    bad = sum(1 for r in _rows if r[0] == BAD)
    warn = sum(1 for r in _rows if r[0] == WARN)
    print()
    if bad:
        print("结果: %d 项异常, %d 项提示" % (bad, warn))
    elif warn:
        print("结果: 正常, %d 项提示" % warn)
    else:
        print("结果: 全部正常")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
