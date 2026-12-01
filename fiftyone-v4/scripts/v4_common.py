"""Shared helpers for the Jina Embeddings v4 multi-vector (late-interaction) stack.

All paths come from tools\\paths.py, which derives the install root from its own
location -- nothing here is tied to the machine this package was built on. This
module MUST be imported before torch/transformers so the cache env vars stick.
"""

import os
import sys

# tools\ sits two levels up from fiftyone-v4\scripts\
_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import paths as _P  # noqa: E402

# ---------------------------------------------------------------- roots
ROOT = _P.ROOT
V4_ROOT = _P.V4_ROOT
FO_ROOT = _P.FO_ROOT
QDRANT_ROOT = _P.QDRANT_ROOT
MODEL_DIR = _P.MODEL_DIR

# ---------------------------------------------------------------- environment
# Pins HF/torch caches inside the install tree, forces offline model loading and
# strips any inherited proxy. Must happen before torch/transformers import.
_P.apply_v4_env()

# ---------------------------------------------------------------- constants
QDRANT_URL = _P.QDRANT_URL
COLLECTION = _P.COLLECTION
VECTOR_NAME = _P.VECTOR_NAME     # named multi-vector
SUB_DIM = _P.SUB_DIM             # jina v4 multi_vector_projector_dim
TASK = _P.TASK
FO_DATASET = _P.FO_DATASET

SAMPLES_JSON = _P.SAMPLES_JSON
LOG_DIR = _P.LOG_DIR
STATE_DIR = _P.STATE_DIR

log = _P.log


# ---------------------------------------------------------------- model
_MODEL = None


def load_model(dtype="bfloat16", max_pixels=None, device="cuda"):
    """Load jina-embeddings-v4 from the local snapshot with the retrieval adapter."""
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    import torch
    from transformers import AutoModel

    torch_dtype = {"bfloat16": torch.bfloat16, "float16": torch.float16,
                   "float32": torch.float32}[dtype]

    model = AutoModel.from_pretrained(
        MODEL_DIR,
        trust_remote_code=True,
        dtype=torch_dtype,
        local_files_only=True,
    )
    model = model.to(device)
    model.eval()

    if max_pixels:
        model.processor.image_processor.max_pixels = max_pixels

    _MODEL = model
    return model


def encode_image_multivector(model, path, max_pixels=None):
    """Return an (n_tokens, 128) float32 numpy array for one image."""
    import numpy as np
    import torch
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        with torch.no_grad():
            out = model.encode_image(
                images=[im],
                task=TASK,
                return_multivector=True,
                max_pixels=max_pixels,
            )
    vec = out[0]
    if isinstance(vec, torch.Tensor):
        vec = vec.detach().to(torch.float32).cpu().numpy()
    return np.ascontiguousarray(vec, dtype=np.float32)


def encode_query_multivector(model, text):
    """Return an (n_tokens, 128) float32 numpy array for a query string.

    `prompt_name="query"` selects Jina's retrieval *query* prompt, which is what
    makes text-to-image late interaction work.
    """
    import numpy as np
    import torch

    with torch.no_grad():
        out = model.encode_text(
            texts=[text],
            task=TASK,
            prompt_name="query",
            return_multivector=True,
        )
    vec = out[0]
    if isinstance(vec, torch.Tensor):
        vec = vec.detach().to(torch.float32).cpu().numpy()
    return np.ascontiguousarray(vec, dtype=np.float32)


# ---------------------------------------------------------------- qdrant
def qdrant_client(timeout=120):
    from qdrant_client import QdrantClient

    return QdrantClient(url=QDRANT_URL, timeout=timeout)


def fo_env():
    """Environment for subprocesses that run in the FiftyOne venv.

    This process pins HF_HOME and the offline flags at the V4 cache; a FiftyOne
    subprocess needs its own paths back.
    """
    env = _P.fiftyone_env()
    env.pop("HF_HUB_OFFLINE", None)
    env.pop("TRANSFORMERS_OFFLINE", None)
    return env
