"""Which step of a grading an AI call belongs to (reading a page, solving
the key, grading...). Set by the grading code, read by the evaluation tools
to show what each step costs. Each asyncio task keeps its own value."""
import contextvars

AI_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("ai_stage", default="-")
