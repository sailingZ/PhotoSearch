"""Single source of truth for every path in the stack (Python side).

Nothing here is written at install time. The install root is derived from this
file's own location, so the whole tree can be moved to any drive or folder and
keep working -- see `fix-paths.ps1` for the four files that genuinely cannot
self-locate (FiftyOne's config.json, Qdrant's config.yaml, two pyvenv.cfg).

Layout::

    <ROOT>/
      fiftyone/          V2 venv + FiftyOne app + mongo database + model weights
      fiftyone-v4/       V4 venv + indexer + search service
      qdrant/            vector store
      tools/             this file, paths.psm1, library manager
      library.txt        image library location (one line, absolute path)

Import this before torch/transformers so the cache env vars stick.
"""

import os
import sys

# ------------------------------------------------------------------ roots
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))

# Normally the root is simply the parent of tools\. The env override exists so
# these tools can also be pointed at a tree that is not laid out as an install
# (for instance, a separate development environment).
ROOT = os.environ.get("PHOTOSEARCH_ROOT") or os.path.dirname(TOOLS_DIR)

FO_ROOT = os.path.join(ROOT, "fiftyone")
V4_ROOT = os.path.join(ROOT, "fiftyone-v4")
QDRANT_ROOT = os.path.join(ROOT, "qdrant")

FO_PYTHON = os.path.join(FO_ROOT, "venv", "Scripts", "python.exe")
V4_PYTHON = os.path.join(V4_ROOT, "venv", "Scripts", "python.exe")

MODEL_DIR = os.path.join(
    FO_ROOT, "data", "models", "jina_embeddings_v4", "jina-embeddings-v4"
)

SAMPLES_JSON = os.path.join(V4_ROOT, "state", "samples.json")
LOG_DIR = os.path.join(V4_ROOT, "logs")
STATE_DIR = os.path.join(V4_ROOT, "state")

_LIBRARY_FILE = os.path.join(ROOT, "library.txt")


# ------------------------------------------------------------------ library
def library_dir():
    """Where the images live. Written by the installer, editable by the user.

    Kept in a plain text file rather than baked into scripts so that moving the
    library never requires touching code -- `tools\\library-manager.ps1` rewrites
    this file and then repairs both FiftyOne and Qdrant to match.
    """
    try:
        # utf-8-sig, not utf-8: PowerShell 5.1's Set-Content -Encoding UTF8
        # always writes a BOM, and a stray ﻿ silently becomes part of the
        # path -- every file check then fails on a directory that plainly exists.
        with open(_LIBRARY_FILE, encoding="utf-8-sig") as f:
            path = f.read().strip().strip('"')
    except FileNotFoundError:
        path = ""
    return path or os.path.join(ROOT, "library")


def set_library_dir(path):
    """Record a new library location. Does NOT migrate data -- see relocate.py."""
    full = os.path.abspath(path)
    with open(_LIBRARY_FILE, "w", encoding="utf-8", newline="") as f:
        f.write(full)
    return full


# ------------------------------------------------------------------ constants
QDRANT_URL = "http://127.0.0.1:6333"
COLLECTION = "product_photography_jina_v4_mv"
VECTOR_NAME = "colvec"          # named multi-vector
SUB_DIM = 128                   # jina v4 multi_vector_projector_dim
TASK = "retrieval"
FO_DATASET = "product-photography"

SEARCH_URL = "http://127.0.0.1:5152"
FIFTYONE_PORT = 5151
SEARCH_PORT = 5152


# ------------------------------------------------------------------ environment
def apply_v4_env():
    """Pin caches/temp inside the install tree, and force offline model loading.

    Must run before torch/transformers are imported. `setdefault` so a caller
    that deliberately overrides something keeps winning.
    """
    env = {
        "HF_HOME": os.path.join(V4_ROOT, "cache", "huggingface"),
        "HF_HUB_CACHE": os.path.join(V4_ROOT, "cache", "huggingface", "hub"),
        "HUGGINGFACE_HUB_CACHE": os.path.join(V4_ROOT, "cache", "huggingface", "hub"),
        "TORCH_HOME": os.path.join(V4_ROOT, "cache", "torch"),
        "TRANSFORMERS_CACHE": os.path.join(V4_ROOT, "cache", "huggingface", "hub"),
        "TMP": os.path.join(V4_ROOT, "temp"),
        "TEMP": os.path.join(V4_ROOT, "temp"),
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
        # weights are already on disk; never reach out to the hub
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    # Assigned, not setdefault: this install has to be hermetic. Any machine that
    # already runs some other AI tool is likely to carry a system-wide HF_HOME,
    # and inheriting it silently sends model resolution somewhere outside the
    # install tree -- the classic "works on four machines, breaks on the fifth".
    for k, v in env.items():
        os.environ[k] = v

    # Everything this stack talks to (Qdrant, mongod, itself) is on 127.0.0.1 and
    # the model loads offline, so an inherited SOCKS/HTTP proxy only breaks
    # things. The original build hardcoded a proxy here; colleagues do not have
    # one, which is exactly why it is stripped rather than set.
    for pv in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy",
               "HTTPS_PROXY", "https_proxy"):
        os.environ.pop(pv, None)

    for p in (env["HF_HUB_CACHE"], env["TORCH_HOME"], env["TMP"], LOG_DIR,
              STATE_DIR):
        os.makedirs(p, exist_ok=True)


def fiftyone_env():
    """Environment for subprocesses that run in the *FiftyOne* venv."""
    env = dict(os.environ)
    env.update({
        "FIFTYONE_CONFIG_PATH": os.path.join(FO_ROOT, "config.json"),
        "FIFTYONE_APP_CONFIG_PATH": os.path.join(FO_ROOT, "app-config.json"),
        "FIFTYONE_BRAIN_CONFIG_PATH": os.path.join(FO_ROOT, "brain-config.json"),
        "PYTHONPATH": os.path.join(FO_ROOT, "brain_backends"),
        "TMP": os.path.join(FO_ROOT, "temp"),
        "TEMP": os.path.join(FO_ROOT, "temp"),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
    })
    return env


def log(msg, stream=sys.stdout):
    import datetime

    stream.write(
        "[%s] %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    )
    stream.flush()
