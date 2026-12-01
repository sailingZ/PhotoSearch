"""FiftyOne Brain similarity backend backed by Jina v4 late interaction (MaxSim).

Registered in fiftyone/brain-config.json so that FiftyOne's own
magnifier in the Samples grid performs a true multi-vector MaxSim search.

This module runs inside the *V2* FiftyOne process, so it must not import torch
or transformers. It is a thin HTTP client for the V4 service on :5152, which
owns the model and talks to Qdrant. The base class collapses a prompt into a
single vector before `_kneighbors` (see fiftyone/brain/similarity.py
`_parse_query`); `_parse_query` is overridden here so the prompt reaches the V4
service intact and stays multi-vector end to end.
"""

import json
import logging
import urllib.error
import urllib.request

from fiftyone.brain.similarity import (
    Similarity,
    SimilarityConfig,
    SimilarityIndex,
)

logger = logging.getLogger(__name__)

DEFAULT_SERVICE_URL = "http://127.0.0.1:5152"


class JinaV4MaxSimSimilarityConfig(SimilarityConfig):
    """Configuration for the Jina v4 MaxSim similarity backend.

    Args:
        service_url: base URL of the V4 search service
        collection: Qdrant collection holding the multi-vectors
        timeout: HTTP timeout in seconds (the first query pays model load)
    """

    def __init__(
        self,
        service_url=DEFAULT_SERVICE_URL,
        collection="product_photography_jina_v4_mv",
        timeout=180,
        **kwargs,
    ):
        kwargs.setdefault("supports_prompts", True)
        super().__init__(**kwargs)
        self.service_url = service_url.rstrip("/")
        self.collection = collection
        self.timeout = timeout

    @property
    def method(self):
        return "jina_v4_maxsim"

    @property
    def max_k(self):
        return None

    @property
    def supports_least_similarity(self):
        return False

    @property
    def supported_aggregations(self):
        return ("mean",)


class JinaV4MaxSimSimilarity(Similarity):
    """Factory for :class:`JinaV4MaxSimIndex`.

    The name matters: FiftyOne derives the run class from the config class name
    by stripping the ``Config`` suffix (``fiftyone/core/runs.py:87``).
    """

    def ensure_requirements(self):
        pass

    def initialize(self, samples, brain_key):
        return JinaV4MaxSimIndex(
            samples, self.config, brain_key, backend=self
        )


class JinaV4MaxSimIndex(SimilarityIndex):
    """Similarity index whose vectors live in Qdrant, not in FiftyOne."""

    def __init__(self, samples, config, brain_key, backend=None):
        super().__init__(samples, config, brain_key, backend=backend)

    # The vectors are owned by Qdrant; FiftyOne must never try to load or
    # manage embeddings for this run.
    @property
    def is_external(self):
        return True

    @property
    def supports_prompts(self):
        # compute_similarity() derives this from a model instance, which this
        # backend does not have. Late interaction is prompt-native.
        return True

    @property
    def total_index_size(self):
        try:
            return self._get_json("/api/status")["points"]
        except Exception as e:  # noqa: BLE001
            logger.warning("Jina v4 service unreachable: %s", e)
            return 0

    def add_to_index(self, *args, **kwargs):
        raise NotImplementedError(
            "Vectors are managed by the V4 indexer. Run "
            "tools/library-manager.ps1 and choose option 1."
        )

    def remove_from_index(self, *args, **kwargs):
        raise NotImplementedError(
            "Vectors are managed by the V4 indexer, not by FiftyOne."
        )

    def get_embeddings(self, *args, **kwargs):
        raise NotImplementedError(
            "This index stores one (n_tokens x 128) matrix per sample; there "
            "is no single embedding to return."
        )

    def cleanup(self, *args, **kwargs):
        # Deleting the brain run must not delete the Qdrant collection.
        pass

    def _radius_neighbors(self, *args, **kwargs):
        raise NotImplementedError(
            "Radius queries are not supported for MaxSim scores."
        )

    def _parse_query(self, query):
        """Let text prompts through untouched.

        The base implementation embeds prompts into a single vector, which is
        exactly what this backend exists to avoid.
        """
        if isinstance(query, str):
            return [query]
        if isinstance(query, (list, tuple)) and query and all(
            isinstance(q, str) and not _is_object_id(q) for q in query
        ):
            return list(query)
        return super()._parse_query(query)

    def _kneighbors(
        self,
        query=None,
        k=None,
        reverse=False,
        aggregation=None,
        return_dists=False,
    ):
        if query is None:
            raise ValueError("A query is required")
        if reverse:
            raise ValueError(
                "The Jina v4 MaxSim backend does not support least similarity"
            )

        prompts = [q for q in query if isinstance(q, str)]
        if not prompts:
            raise ValueError(
                "The Jina v4 MaxSim backend only supports text prompts; "
                "query by vector or ID is not defined for late interaction"
            )

        # Restrict to the current view so the magnifier composes with the
        # grid's filters. `_curr_sample_ids` is derived from the index's own
        # embedding ID list, which this backend does not have, so read the ids
        # off the view directly.
        candidate_ids = None
        if self.has_view:
            candidate_ids = [str(i) for i in self.view.values("id")]

        limit = k if k is not None else (
            len(candidate_ids) if candidate_ids else self.total_index_size
        )
        limit = max(int(limit or 0), 1)

        results = self._post_json(
            "/api/search",
            {
                "q": prompts[0] if len(prompts) == 1 else " ".join(prompts),
                "limit": limit,
                "sample_ids": candidate_ids,
            },
        )["results"]

        sample_ids = [r["sample_id"] for r in results]
        if return_dists:
            # MaxSim is a similarity; expose it as a negated distance so that
            # smaller is closer, matching FiftyOne's convention.
            return sample_ids, None, [-float(r["score"]) for r in results]
        return sample_ids, None

    # ------------------------------------------------------------------ http
    def _get_json(self, path):
        req = urllib.request.Request(self.config.service_url + path)
        with urllib.request.urlopen(req, timeout=self.config.timeout) as r:
            return json.load(r)

    def _post_json(self, path, payload):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.config.service_url + path,
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as r:
                return json.load(r)
        except urllib.error.URLError as e:
            raise RuntimeError(
                "Jina v4 search service is not reachable at %s (%s). Start it "
                "with tools/start-search-ui.ps1"
                % (self.config.service_url, e)
            )

    @classmethod
    def _from_dict(cls, d, samples, config, brain_key):
        return cls(samples, config, brain_key)


def _is_object_id(value):
    return len(value) == 24 and all(
        c in "0123456789abcdefABCDEF" for c in value
    )
