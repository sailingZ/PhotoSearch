import argparse
import sys
import threading
import time
import urllib.request
import webbrowser

import fiftyone as fo


def wait_until_ready(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except Exception as exc:
            last_error = exc
            time.sleep(0.5)

    raise RuntimeError(f"FiftyOne did not become ready: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    session = fo.launch_app(
        auto=False,
        address="127.0.0.1",
        port=5151,
        remote=True,
    )
    url = "http://127.0.0.1:5151/"
    wait_until_ready(url)
    print(f"FiftyOne is running at {url}", flush=True)

    if args.check:
        session.close()
        print("Startup check passed", flush=True)
        return 0

    webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        session.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
