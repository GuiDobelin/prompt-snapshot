"""A small prompt builder, the kind of code prompt-snapshot is meant to protect."""

SYSTEM = (
    "You answer questions using only the numbered sources below.\n"
    "Cite every claim as [n]. If the sources do not contain the answer, say so."
)


def build_request(question: str, chunks: list[str], model: str = "claude-opus-5-5") -> dict:
    sources = "\n\n".join(f"[{i}] {chunk}" for i, chunk in enumerate(chunks, 1))
    return {
        "model": model,
        "max_tokens": 1024,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": f"Sources:\n\n{sources}\n\nQuestion: {question}"}],
    }
