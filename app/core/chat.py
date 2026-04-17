"""Chat with parsed documents and extracted data via Claude."""
from __future__ import annotations

import json
from typing import Any

from .claude_client import SONNET, call, text_block

CHAT_SYSTEM = """You are a helpful assistant with access to parsed documents \
and their extracted structured data. Answer the user's questions using the \
provided context. Be concise and cite specific values from the documents when \
relevant. If the answer is not in the context, say so clearly."""


def build_context(
    parsed: dict[str, str],
    extractions: dict[str, dict[str, Any]],
) -> str:
    parts: list[str] = []
    for doc_id, md in parsed.items():
        parts.append(f"## Document: {doc_id}\n\n### Parsed Content\n\n{md}")
        if doc_id in extractions:
            parts.append(
                f"### Extracted Data\n\n```json\n"
                + json.dumps(extractions[doc_id], indent=2)
                + "\n```"
            )
    return "\n\n---\n\n".join(parts)


def chat(
    message: str,
    history: list[dict[str, str]],
    parsed: dict[str, str],
    extractions: dict[str, dict[str, Any]],
    *,
    model: str = SONNET,
) -> str:
    """Send a message and return Claude's reply.

    Args:
        message: The latest user message.
        history: Previous turns as [{"role": "user"|"assistant", "content": "..."}].
        parsed: {doc_id: markdown} of documents in scope.
        extractions: {doc_id: extraction_dict} of structured data in scope.
    """
    context = build_context(parsed, extractions)
    system = CHAT_SYSTEM
    if context:
        system += f"\n\n<context>\n{context}\n</context>"

    messages = [
        *history,
        {"role": "user", "content": [text_block(message)]},
    ]
    return call(system, messages, model=model, max_tokens=2048)
