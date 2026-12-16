from rag_prompt import build_request

CHUNKS = [
    "citerag splits documents into chunks and stores their embeddings in Qdrant.",
    "Answers cite the chunks they used, with page numbers for PDFs.",
]


def test_rag_request(prompt_snapshot):
    prompt_snapshot(build_request("Where are embeddings stored?", CHUNKS))


def test_rag_request_without_sources(prompt_snapshot):
    prompt_snapshot(build_request("Where are embeddings stored?", []))
