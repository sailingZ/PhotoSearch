"""Launch the FiftyOne gallery and block.

Deliberately uses the Python API instead of the `fiftyone` console script. The
venv's Scripts\\*.exe launchers embed the absolute path of the python that built
them, so they break the moment the tree is installed anywhere outside the original build location. Calling the API from a plain python.exe keeps the whole install
relocatable -- see tools\\paths.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

os.environ.setdefault("FIFTYONE_CONFIG_PATH", os.path.join(P.FO_ROOT, "config.json"))
os.environ.setdefault("FIFTYONE_APP_CONFIG_PATH",
                      os.path.join(P.FO_ROOT, "app-config.json"))
os.environ.setdefault("FIFTYONE_BRAIN_CONFIG_PATH",
                      os.path.join(P.FO_ROOT, "brain-config.json"))
sys.path.insert(0, os.path.join(P.FO_ROOT, "brain_backends"))

import fiftyone as fo  # noqa: E402


def main():
    # A fresh install ships no images and no database, so on first run the
    # dataset does not exist yet. Create it empty rather than failing: an empty
    # gallery with a clear next step beats a stack trace.
    if P.FO_DATASET in fo.list_datasets():
        ds = fo.load_dataset(P.FO_DATASET)
    else:
        ds = fo.Dataset(P.FO_DATASET)
        ds.persistent = True
        print("已创建空图库 %r。" % P.FO_DATASET)

    if len(ds) == 0:
        print()
        print("图库现在是空的。请运行 图库管理.cmd -> 添加图片，")
        print("导入并建立索引之后才能搜索。")
        print()

    print("图库: %s（%d 张）" % (P.FO_DATASET, len(ds)))
    print("地址: http://127.0.0.1:%d" % P.FIFTYONE_PORT)
    print("检索: http://127.0.0.1:%d" % P.SEARCH_PORT)
    print()
    print("关闭这个窗口即停止图库。")

    # remote=True suppresses the auto-opened browser; the launcher scripts open
    # it themselves so both services are up first.
    session = fo.launch_app(
        ds, address="127.0.0.1", port=P.FIFTYONE_PORT, remote=True
    )
    session.wait(-1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
