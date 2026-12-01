from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Database
    database_url: str = "postgresql://user:password@localhost:5432/ai_tutor"

    # JWT
    secret_key: str = "change-this-secret-key"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection_name: str = "ai-assisted-learning-document"
    qdrant_api_key: str = ""

    # File storage (see app/services/storage.py). With all four R2 values set,
    # files go to Cloudflare R2 (shared by every machine/server); otherwise to
    # `local_storage_dir` on this machine (tests, or before R2 is set up).
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    local_storage_dir: str = "storage"

    # Allowed browser origins (comma-separated) - add the deployed frontend's
    # domain here in production.
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:3000"

    # Email (forgot password) through Brevo's HTTPS API - Render's free plan
    # blocks SMTP. MAIL_FROM_EMAIL must be a sender verified in Brevo.
    brevo_api_key: str = ""
    mail_from_email: str = ""
    mail_from_name: str = "TuHoc"
    # Where links in emails point (the deployed frontend).
    frontend_url: str = "https://tuhoc.hoang-tuhoc.workers.dev"

    # LLM
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    # Steps where a weak judge costs more than it saves: checking a quiz's
    # questions (one call per quiz round) and editing a document's topic
    # list (once per document). gpt-4o-mini let wrong answers through and
    # left duplicate topics in measurements.
    quality_model: str = "gpt-4o"
    # Vision model (OCR of scanned pages, figure captions, and query-time
    # figure inspection). Must support images - gpt-4o-mini does, and it is
    # the cheapest vision-capable model in the GPT-4o family.
    vision_model: str = "gpt-4o-mini"
    # Exam grading's own model (reading photos of exams and handwriting, then
    # grading). Measured 01/12/2026 on two handwritten sets: gpt-4o-mini read
    # 9,5 m as 0,5 m and dropped words from an answer (no score possible);
    # gpt-4o read both right, 3-4x faster, about 0,033 USD a submission.
    exam_vision_model: str = "gpt-4o"
    # Prefer image OCR for exam uploads, retaining selectable PDF text as a fallback.
    exam_handwriting_enabled: bool = True
    # How many OCR / figure-caption calls one document runs at once. The
    # account allows 2,000,000 tokens/minute; one scanned page is ~37,000 with
    # gpt-4o-mini, so 4 at a time stays under it while leaving room for chat.
    vision_concurrency: int = 4

    # Conversation memory sent with each AI Tutor question (every earlier
    # message is re-sent and paid for on every turn): at most this many recent
    # messages AND this many characters in total (~10 exchanges, ~5,300
    # tokens), older ones dropped first; a single message longer than
    # ask_memory_message_chars goes in shortened. A new question is at most
    # chat_message_max_chars (~2.5 A4 pages; longer material belongs in a PDF).
    ask_memory_messages: int = 30
    ask_memory_chars: int = 16000
    ask_memory_message_chars: int = 3000
    chat_message_max_chars: int = 8000

    # Embedding (OpenAI, same OPENAI_API_KEY - see app/ai/embedding.py). The
    # dimension must match the Qdrant collection's vectors.
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = 768

    # Retrieval: chunks scoring below this cosine similarity are dropped as
    # unrelated (chat with documents, "Học" lessons; the reading view searches
    # one document and keeps its best chunks with no cutoff). Depends on the
    # embedding model - retune it after changing models. Measured with
    # text-embedding-3-small: relevant questions mostly score 0.35-0.67,
    # clearly unrelated ones 0.15-0.21 ("thủ đô của Pháp" on a lecture).
    rag_score_threshold: float = 0.3

    class Config:
        env_file = ".env"
        case_sensitive = False
        # A teammate's older .env may still carry keys this version dropped
        # (OBJECT_STORAGE_*, AI_WORKER_URL, ...) - ignore them instead of
        # refusing to start.
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
