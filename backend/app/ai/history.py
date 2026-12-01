"""How much of a conversation goes back to the model with each question.

Every earlier message is re-sent (and paid for) on every turn, so the history
is bounded by size, not just by count: a few pasted pages must not crowd out
the rest of the conversation or make each later question cost several times
the first one.
"""
from typing import Any, Dict, List

SHORTENED = "\n…(đã rút gọn)"


def trim_history(
    messages: List[Dict[str, Any]],
    max_messages: int,
    max_chars: int,
    max_each: int,
) -> List[Dict[str, Any]]:
    """The newest messages (oldest first, as given) that fit:
    at most `max_messages`, each cut to `max_each` characters (with a note
    that it was shortened), and `max_chars` in total - older ones are dropped
    first. Each message is a dict with at least "content"; other keys are kept.
    """
    kept: List[Dict[str, Any]] = []
    total = 0
    for message in reversed(messages[-max_messages:] if max_messages > 0 else []):
        content = message.get("content") or ""
        if len(content) > max_each:
            content = content[:max_each].rstrip() + SHORTENED
        if total + len(content) > max_chars:
            break
        total += len(content)
        kept.append({**message, "content": content})
    kept.reverse()
    return kept
