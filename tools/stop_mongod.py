"""Shut down FiftyOne's embedded mongod cleanly.

NEVER kill this process with Stop-Process -Force. On the machine this package
was built from, force-killing mongod right after a bulk import lost all 3217
freshly imported samples: the dataset document survived but the samples
collection came back empty, so the App showed "No samples yet" while search on
:5152 kept working (the vectors live in Qdrant, not FiftyOne) -- which makes the
damage read as a UI glitch rather than data loss.

The safe sequence is fsync, then the admin shutdown command.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

sys.path.insert(0, os.path.join(P.FO_ROOT, "brain_backends"))
sys.path.insert(0, os.path.join(P.V4_ROOT, "scripts"))
os.environ.setdefault("FIFTYONE_CONFIG_PATH", os.path.join(P.FO_ROOT, "config.json"))


def _still_listening():
    """True while *our* mongod is still up.

    Uses the same install-scoped discovery as everything else, so a mongod
    belonging to another project on the same machine never counts.
    """
    from export_samples import find_running_mongo_port

    try:
        return find_running_mongo_port(strict=False) is not None
    except Exception:  # noqa: BLE001
        return False


def main():
    try:
        import fiftyone.core.odm as foo
    except Exception as e:  # noqa: BLE001
        print("无法导入 fiftyone: %s" % e)
        return 1

    try:
        db = foo.get_db_conn()
    except Exception as e:  # noqa: BLE001
        print("没有正在运行的 mongod，或无法连接: %s" % e)
        return 0

    try:
        db.client.admin.command("fsync")
        print("已 fsync，数据落盘完成。")
    except Exception as e:  # noqa: BLE001
        print("fsync 失败: %s" % e)
        print("中止，不执行关闭 -- 强行关闭可能丢数据。")
        return 1

    # mongod drops the connection as it exits, so this virtually always raises.
    # Do NOT try to classify the exception: on a Chinese Windows the socket
    # error is localised ("远程主机强迫关闭了一个现有的连接"), so matching English
    # keywords reports a perfectly clean shutdown as a failure. Check the
    # outcome instead -- that is locale-independent.
    try:
        db.client.admin.command("shutdown")
    except Exception:  # noqa: BLE001
        pass

    for _ in range(30):
        time.sleep(0.5)
        if not _still_listening():
            print("mongod 已干净关闭。")
            return 0

    print("mongod 在 15 秒后仍在运行。请勿强制结束进程 -- 再运行一次本脚本。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
