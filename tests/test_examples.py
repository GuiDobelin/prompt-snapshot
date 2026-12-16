"""The README example is real: its committed snapshots must match what the builder produces."""

import sys
from pathlib import Path

from prompt_snapshot import SnapshotStore

EXAMPLES = Path(__file__).parent.parent / "examples"
sys.path.insert(0, str(EXAMPLES))

from rag_prompt import build_request  # noqa: E402
from test_rag_prompt import CHUNKS  # noqa: E402


def test_example_snapshots_are_up_to_date():
    store = SnapshotStore(
        EXAMPLES / "__prompt_snapshots__" / "test_rag_prompt", update=False, create_missing=False
    )
    store.assert_match(build_request("Where are embeddings stored?", CHUNKS), "test_rag_request")
    store.assert_match(
        build_request("Where are embeddings stored?", []), "test_rag_request_without_sources"
    )
