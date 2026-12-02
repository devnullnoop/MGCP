"""Vector store for MGCP semantic lesson retrieval using Qdrant.

Qdrant API Reference (v1.12+):
- Local mode: QdrantClient(path="~/.mgcp/qdrant")
- Server mode: QdrantClient(host="localhost", port=6333)
- Same API for both modes

Distance metric: Cosine (normalized embeddings)
Embedding model: BAAI/bge-base-en-v1.5 (768 dimensions)

Note: Qdrant local mode requires UUID point IDs. We use uuid5 with a
namespace to generate deterministic UUIDs from string lesson IDs, and
store the original ID in the payload for retrieval.
"""

import logging
import os
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from .embedding import EMBEDDING_DIMENSION, embed, embed_batch, embed_query
from .models import Lesson

logger = logging.getLogger("mgcp.qdrant_vector_store")

# Namespace for generating deterministic UUIDs from lesson IDs
MGCP_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def string_to_uuid(s: str) -> str:
    """Convert a string to a deterministic UUID string."""
    return str(uuid.uuid5(MGCP_NAMESPACE, s))


def describe_lock_holder() -> str:
    """Name the processes holding the embedded Qdrant lock, or "".

    Embedded Qdrant takes an EXCLUSIVE lock on its storage directory: one client
    per path. So a second MGCP process, a dashboard, or a stale server from a
    previous session locks everyone else out, and the symptom is an error about
    storage already being accessed that names nobody.

    Returns "" when the lock is irrelevant or the holder cannot be determined:
    server mode has no such lock, and `lsof` is absent on some systems. This is a
    diagnostic, so it never raises. A diagnostic that can fail the call it is
    diagnosing is worse than no diagnostic.
    """
    if get_qdrant_url():
        return ""
    lock_file = Path(get_default_qdrant_path()) / ".lock"
    if not lock_file.exists():
        return ""
    try:
        import os
        import subprocess

        pids = subprocess.run(
            ["lsof", "-t", str(lock_file)],
            capture_output=True, text=True, timeout=3,
        ).stdout.split()
        # Never report ourselves. A failed open leaves this process holding the
        # lock file briefly, so lsof lists it, and naming the caller as the
        # culprit points at the wrong process to stop.
        own = str(os.getpid())
        pids = [pid for pid in pids if pid != own]
        if not pids:
            return ""
        described = []
        for pid in pids[:3]:
            cmd = subprocess.run(
                ["ps", "-o", "command=", "-p", pid],
                capture_output=True, text=True, timeout=3,
            ).stdout.strip()
            if cmd:
                short = " ".join(Path(part).name for part in cmd.split()[:3])
                described.append(f"PID {pid} ({short})")
            else:
                described.append(f"PID {pid}")
        return " Currently held by: " + "; ".join(described) + "."
    except Exception:  # mgcp: allow-broad-except a diagnostic must not raise
        return ""


def get_default_qdrant_path() -> str:
    """Get the default Qdrant path, respecting MGCP_DATA_DIR env var."""
    data_dir = os.environ.get("MGCP_DATA_DIR")
    if data_dir:
        return str(Path(data_dir) / "qdrant")
    return os.path.expanduser("~/.mgcp/qdrant")


DEFAULT_QDRANT_PATH = get_default_qdrant_path()


def get_qdrant_url() -> str | None:
    """The Qdrant server URL, or None for embedded mode.

    Embedded stays the default on purpose: a single-session user should never
    have to run a server to use MGCP. Opting in to server mode — which is what
    lets concurrent sessions and the dashboard share one store, since embedded
    Qdrant permits exactly one client per path — can be done two ways:

    1. `MGCP_QDRANT_URL` in the environment, which wins.
    2. `qdrant_url` in the config file, written by `mgcp-qdrant setup`.

    The config file is what makes multi-session actually reachable. An MCP
    server is spawned by the LLM client, so its environment is whatever that
    client passes; `export MGCP_QDRANT_URL=...` in a shell never reaches it.
    Several sessions sharing one store means several such processes, and a file
    in the data directory is readable by all of them.
    """
    url = os.environ.get("MGCP_QDRANT_URL", "").strip()
    if url:
        return url
    from .config import get_value

    configured = get_value("qdrant_url")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    return None


def qdrant_client_args(persist_path: str | Path) -> dict:
    """Arguments for QdrantClient, in whichever mode is configured.

    One resolver for every construction site, so the two modes can never
    disagree about which store a process is talking to — a misconfigured
    second session writing to the other store would be silent and very hard
    to notice.
    """
    url = get_qdrant_url()
    if url:
        args: dict = {"url": url}
        api_key = os.environ.get("MGCP_QDRANT_API_KEY", "").strip()
        if api_key:
            args["api_key"] = api_key
        return args
    return {"path": str(persist_path)}


class QdrantVectorStore:
    """Semantic search over lessons using Qdrant."""

    def __init__(
        self,
        persist_path: str = DEFAULT_QDRANT_PATH,
        collection_name: str = "lessons",
        client: QdrantClient | None = None,
    ):
        self.persist_path = Path(os.path.expanduser(persist_path))
        self.collection_name = collection_name
        self.server_mode = get_qdrant_url() is not None
        if not self.server_mode:
            # Only embedded mode needs the directory; in server mode the data
            # lives wherever the server keeps it.
            self.persist_path.mkdir(parents=True, exist_ok=True)

        # IMPORTANT: embedded Qdrant allows ONE client per path, which is why
        # stores share a client where they can and why server mode exists.
        self.client = client or QdrantClient(**qdrant_client_args(self.persist_path))

        # Ensure collection exists
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        """Create the collection if it does not exist, tolerating a race.

        This is check-then-act, which is safe in embedded mode because there is
        only ever one client. In server mode it is not: two sessions starting
        at the same moment both see "not exists", both POST a create, and the
        loser gets 409 Conflict. Measured against a real server — the second
        process died on startup, which would have made concurrent sessions
        unusable for exactly the people server mode is for.

        Another writer winning the race is success, not failure: the collection
        we wanted now exists. Anything else still raises.
        """
        collections = self.client.get_collections().collections
        exists = any(c.name == self.collection_name for c in collections)
        if exists:
            return

        try:
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=EMBEDDING_DIMENSION,
                    distance=Distance.COSINE,
                ),
            )
            logger.info(f"Created collection '{self.collection_name}'")
        except Exception as exc:
            if "already exists" not in str(exc):
                raise
            logger.debug(
                "collection '%s' was created concurrently by another process",
                self.collection_name,
            )

    def add_lesson(self, lesson: Lesson) -> None:
        """Add or update a lesson in the vector store."""
        text = self._lesson_to_text(lesson)
        vector = embed(text)
        point_id = string_to_uuid(lesson.id)

        self.client.upsert(
            collection_name=self.collection_name,
            points=[
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload={
                        "lesson_id": lesson.id,  # Store original ID for retrieval
                        "trigger": lesson.trigger,
                        "action": lesson.action,
                        # A LIST, not a joined string. Qdrant's MatchValue is exact
                        # equality on the whole field, so a payload of
                        # "git,commits,workflow" could never match a filter for "git".
                        # Every tag-filtered search in this system's history returned
                        # empty, unnoticed because no shipped caller passed `tags`.
                        # On a list payload MatchValue matches if any element equals.
                        "tags": list(lesson.tags),
                        "parent_id": lesson.parent_id or "",
                        "usage_count": lesson.usage_count,
                        "text": text,  # Store for similarity search
                    },
                )
            ],
        )

    def remove_vector_lesson(self, lesson_id: str) -> None:
        """Remove a lesson from the vector store.

        Deleting an absent point is a no-op in Qdrant, so there is no
        not-found case to report. The warning below covers the one real
        failure: Qdrant erroring after the SQLite delete already committed,
        which leaves an orphaned vector.
        """
        try:
            point_id = string_to_uuid(lesson_id)
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=[point_id],
            )
        except Exception as e:
            logger.warning(f"Failed to remove lesson '{lesson_id}' from vector store: {e}")

    # Calibrated, not chosen. BGE cosine on normalised English prose almost never
    # falls below ~0.45 for any two texts, so the old 0.3 floor admitted
    # everything and `limit` did all the filtering. 0.30 and 0.43 return
    # byte-identical results: the old value was not a threshold at all.
    #
    # KNOWN LIMIT, measured on the live 238-lesson store: the score tracks query
    # LENGTH as much as relevance. Top-1 for full-sentence queries runs
    # 0.586-0.791; for 2-4 word phrases ("it crashed", "make it faster") it runs
    # 0.486-0.725; for queries with no right answer at all it still reaches
    # 0.580. The short-query band overlaps the noise band, so NO single floor
    # separates them. Closing that needs length normalisation or a reranker,
    # not a different constant.
    #
    # Measured on the 26 positives / 8 hard negatives in
    # tests/benchmark_data/retrieval_queries.yaml, PLUS the 2-4 word shapes
    # query_lessons' own docstring instructs agents to send:
    #
    #   floor   P@1    P@3   posEmpty  negEmpty   documented short queries lost
    #   0.30    0.96   0.56    0.00      0.00      0/10
    #   0.52    0.96   0.59    0.00      0.50      0/10
    #   0.55    0.96   0.67    0.00      0.62      1/10
    #   0.58    0.96   0.71    0.00      0.88      2/10
    #
    # THE FLOOR STAYS AT 0.30, AND THE TABLE ABOVE IS WHY — it is the evidence
    # that raising it does not work, not evidence for a better number.
    #
    # The decisive measurement, top-1 against the live 238-lesson store:
    #
    #   0.486  "clean up the architecture"           RELEVANT
    #   0.491  "it crashed"                          RELEVANT
    #   0.506  "my sourdough loaf will not rise"      OFF-TOPIC
    #   0.533  "make it faster"                      RELEVANT
    #   0.547  "performance optimization"            RELEVANT
    #
    # An off-topic query outscores two genuinely relevant ones. The bands are
    # interleaved, not merely adjacent, so there is no constant that admits the
    # relevant queries and rejects the noise — any floor <= 0.486 lets sourdough
    # through, any floor >= 0.507 silences "it crashed". This is a property of
    # the scores, not a tuning problem.
    #
    # It also matches a contract the codebase already tests:
    # tests/test_trigger_coverage.py asserts that short natural phrasings return
    # a match. 52 pass at 0.30; 8 fail at 0.52; 13 at 0.55. And P@1 is 0.96 at
    # EVERY floor — raising it buys nothing at rank 1 and costs recall at the
    # shape agents actually send.
    #
    # TESTED AND REJECTED, so nobody retries it: score PEAKEDNESS (top-1 minus
    # the mean of the tail, absolute or relative) does not separate them either.
    # Relative gap runs 0.042-0.140 for relevant queries and 0.046-0.135 for
    # off-topic ones — fully overlapping. "best hiking trails in the pacific
    # northwest" is more peaked (0.135) than "error handling" (0.065). The
    # distribution shape carries no signal here.
    #
    # The errors are also asymmetric. A lesson wrongly withheld is invisible —
    # the agent never learns it existed and repeats the mistake the lesson was
    # written to prevent. A lesson wrongly included costs one line of context
    # the agent discards.
    #
    # So: 0.30 is honestly not a threshold (it returns byte-identical results to
    # 0.43, and rejects none of the hard negatives), and that is a REAL defect —
    # the system cannot currently answer "nothing relevant". But a constant is
    # the wrong instrument to fix it with, because the short-query band and the
    # noise band overlap. The fix is length normalisation or a reranker. Until
    # one of those lands, leaving the floor open and accepting noise is the
    # lesser harm.
    #
    # Do not raise this without re-running BOTH `python -m tests.retrieval_benchmark`
    # AND tests/test_trigger_coverage.py. A set of long queries alone will
    # happily justify a floor that starves the shape agents actually send —
    # that is exactly how 0.55 got picked.
    DEFAULT_MIN_SCORE = 0.30

    def search(
        self,
        query: str,
        limit: int = 5,
        min_score: float = DEFAULT_MIN_SCORE,
        tags: list[str] | None = None,
    ) -> list[tuple[str, float]]:
        """Search for relevant lessons.

        Args:
            query: Search query text
            limit: Max results
            min_score: Minimum similarity score (see DEFAULT_MIN_SCORE)
            tags: Optional tag filter

        Returns:
            List of (lesson_id, score) tuples, sorted by relevance
        """
        query_vector = embed_query(query)

        # Tags are an OR: one matching tag qualifies a lesson. MatchValue is
        # exact equality per element and the payload is a list (see add_lesson).
        query_filter = None
        if tags:
            query_filter = Filter(should=[
                FieldCondition(key="tags", match=MatchValue(value=tag))
                for tag in tags
            ])

        results = self.client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=["lesson_id"],  # Need lesson_id to return original ID
        )

        matches = []
        for point in results.points:
            # Qdrant returns cosine similarity directly (0-1 for normalized vectors)
            score = point.score
            if score >= min_score:
                lesson_id = point.payload.get("lesson_id", str(point.id))
                matches.append((lesson_id, score))

        return matches

    def get_all_ids(self) -> list[str]:
        """Get all lesson IDs in the store."""
        # Scroll through all points
        ids = []
        offset = None

        while True:
            result, offset = self.client.scroll(
                collection_name=self.collection_name,
                limit=1000,
                offset=offset,
                with_payload=["lesson_id"],
                with_vectors=False,
            )
            for p in result:
                lesson_id = p.payload.get("lesson_id", str(p.id))
                ids.append(lesson_id)
            if offset is None:
                break

        return ids

    def count(self) -> int:
        """Get total number of lessons in store."""
        info = self.client.get_collection(self.collection_name)
        return info.points_count

    def _lesson_to_text(self, lesson: Lesson) -> str:
        """Convert lesson to searchable text."""
        parts = [
            f"Trigger: {lesson.trigger}",
            f"Action: {lesson.action}",
        ]
        if lesson.rationale:
            parts.append(f"Rationale: {lesson.rationale}")
        if lesson.tags:
            parts.append(f"Tags: {', '.join(lesson.tags)}")
        if lesson.examples:
            for ex in lesson.examples[:2]:
                parts.append(f"Example ({ex.label}): {ex.code}")

        return "\n".join(parts)

    def rebuild_index(self, lessons: list[Lesson]) -> None:
        """Rebuild the entire index from a list of lessons."""
        # Clear existing by recreating collection
        try:
            self.client.delete_collection(self.collection_name)
        except Exception as exc:
            # A missing collection is the normal case on a fresh store, so this
            # does not raise. It is logged because the other reason it fires is
            # a store that refused the delete, and a silent pass there rebuilds
            # on top of the old points instead of replacing them.
            logger.debug("could not drop %s before rebuild: %s",
                         self.collection_name, exc)

        self._ensure_collection()

        # Batch add all lessons
        if not lessons:
            return

        texts = [self._lesson_to_text(lesson) for lesson in lessons]
        vectors = embed_batch(texts)

        points = [
            PointStruct(
                id=string_to_uuid(lesson.id),
                vector=vector,
                payload={
                    "lesson_id": lesson.id,  # Store original ID for retrieval
                    "trigger": lesson.trigger,
                    "action": lesson.action,
                    "tags": list(lesson.tags),  # list, not joined — see add_lesson
                    "parent_id": lesson.parent_id or "",
                    "usage_count": lesson.usage_count,
                    "text": texts[i],
                },
            )
            for i, (lesson, vector) in enumerate(zip(lessons, vectors))
        ]

        # Batch upsert
        self.client.upsert(
            collection_name=self.collection_name,
            points=points,
        )

    # Workflow collection support (moved from server.py direct access)
    def get_or_create_workflow_collection(self) -> str:
        """Get or create the workflows collection.

        Returns the collection name for use in workflow queries.
        """
        workflow_collection = "workflows"
        collections = self.client.get_collections().collections
        exists = any(c.name == workflow_collection for c in collections)

        if not exists:
            self.client.create_collection(
                collection_name=workflow_collection,
                vectors_config=VectorParams(
                    size=EMBEDDING_DIMENSION,
                    distance=Distance.COSINE,
                ),
            )
            logger.info(f"Created collection '{workflow_collection}'")

        return workflow_collection

    def upsert_workflow(self, workflow_id: str, searchable_text: str, metadata: dict) -> None:
        """Upsert a workflow into the workflows collection."""
        collection = self.get_or_create_workflow_collection()
        vector = embed(searchable_text)
        point_id = string_to_uuid(workflow_id)

        self.client.upsert(
            collection_name=collection,
            points=[
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload={
                        "workflow_id": workflow_id,  # Store original ID
                        **metadata,
                        "text": searchable_text,
                    },
                )
            ],
        )

    def query_workflows(self, query: str, limit: int = 10) -> list[tuple[str, float, dict]]:
        """Query workflows by semantic similarity.

        Returns:
            List of (workflow_id, score, metadata) tuples
        """
        collection = self.get_or_create_workflow_collection()
        query_vector = embed_query(query)

        results = self.client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=limit,
            with_payload=True,
        )

        matches = []
        for point in results.points:
            payload = point.payload or {}
            workflow_id = payload.get("workflow_id", str(point.id))
            # Remove internal fields from metadata
            metadata = {k: v for k, v in payload.items() if k not in ("text", "workflow_id")}
            matches.append((workflow_id, point.score, metadata))

        return matches

    def remove_workflow(self, workflow_id: str) -> None:
        """Remove a workflow from the workflows collection.

        Deleting an absent point is a no-op in Qdrant. A failure is logged,
        because the SQLite delete has already committed by this point.
        """
        try:
            self.client.delete(
                collection_name=self.get_or_create_workflow_collection(),
                points_selector=[string_to_uuid(workflow_id)],
            )
        except Exception as e:
            logger.warning(f"Failed to remove workflow '{workflow_id}' from vector store: {e}")

    # Community summary collection support
    def get_or_create_community_collection(self) -> str:
        """Get or create the community_summaries collection.

        Returns the collection name for use in community queries.
        """
        community_collection = "community_summaries"
        collections = self.client.get_collections().collections
        exists = any(c.name == community_collection for c in collections)

        if not exists:
            self.client.create_collection(
                collection_name=community_collection,
                vectors_config=VectorParams(
                    size=EMBEDDING_DIMENSION,
                    distance=Distance.COSINE,
                ),
            )
            logger.info(f"Created collection '{community_collection}'")

        return community_collection

    def upsert_community_summary(
        self, community_id: str, searchable_text: str, metadata: dict
    ) -> None:
        """Upsert a community summary into the community_summaries collection."""
        collection = self.get_or_create_community_collection()
        vector = embed(searchable_text)
        point_id = string_to_uuid(f"community-{community_id}")

        self.client.upsert(
            collection_name=collection,
            points=[
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload={
                        "community_id": community_id,
                        **metadata,
                        "text": searchable_text,
                    },
                )
            ],
        )

    def query_community_summaries(
        self, query: str, limit: int = 5
    ) -> list[tuple[str, float, dict]]:
        """Query community summaries by semantic similarity.

        Returns:
            List of (community_id, score, metadata) tuples
        """
        collection = self.get_or_create_community_collection()
        query_vector = embed_query(query)

        results = self.client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=limit,
            with_payload=True,
        )

        matches = []
        for point in results.points:
            payload = point.payload or {}
            community_id = payload.get("community_id", str(point.id))
            metadata = {
                k: v
                for k, v in payload.items()
                if k not in ("text", "community_id")
            }
            matches.append((community_id, point.score, metadata))

        return matches
