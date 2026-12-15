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
    # OCR of scanned document pages only (vision.ocr_page). Measured 02/12/2026
    # on 10 number-rich pages (grading_eval/ocr_docs.py): gpt-4o misread 3,2%
    # of the numbers and lost 9,7% of the words, gpt-4o-mini 6,5% and 16,7%;
    # gpt-4o was also faster (7 s vs 13 s a page) at about 0,013 USD a page.
    ocr_model: str = "gpt-4o"
    # Exam grading's own model (reading photos of exams and handwriting, then
    # grading). Measured 01/12/2026 on two handwritten sets: gpt-4o-mini read
    # 9,5 m as 0,5 m and dropped words from an answer (no score possible);
    # gpt-4o read both right, 3-4x faster, about 0,033 USD a submission.
    # Since 15/12/2026 the photos are read by exam_sheet_model below, and this
    # model solves and grades: gpt-6.2-sol worked out 31 of 31 chemistry keys
    # right (4 more held back) and made none of gpt-4o's 3 wrong maths keys, at
    # a slightly lower cost.
    exam_vision_model: str = "gpt-6.2-sol"
    # Plan V (15/12/2026): the photos of a submission are read once each by this
    # model - printed questions, circled answers and handwriting together
    # (app/services/exam_sheet.py). Measured on 35 circled answers: 35 right,
    # against 12-13 with the two separate gpt-4o readings; about 0,02-0,03 USD
    # a photo. "" = the separate readings (exam_read_model / exam_vision_model),
    # which also take over when this reading fails and for official keys.
    exam_sheet_model: str = "gpt-6.2-sol"
    # A cheaper model reads the same photo again; the questions the two differ
    # on are shown to the learner first. "" = no second reading.
    exam_sheet_check_model: str = "gpt-5.6-luna"
    # Cost step C2 (02/12/2026): each exam page is first read by this cheaper
    # model; only a page it is unsure of is read again by exam_vision_model.
    # The learner checks every reading before grading. "" = read with
    # exam_vision_model straight away.
    exam_read_model: str = "gpt-4o-mini"
    # B5 (A/B measurement): model matching the answers to the questions (text
    # only). "" = exam_vision_model.
    exam_match_model: str = ""
    # Prefer image OCR for exam uploads, retaining selectable PDF text as a fallback.
    exam_handwriting_enabled: bool = True
    # Read each page once, then wait for the learner to check / correct the
    # readings beside the photos ("awaiting_review") before grading. Off:
    # read and grade in one go (the evaluation tools and older tests).
    exam_review_before_grading: bool = True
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
    # Hybrid search (H9, research/rag_eval): the vector search's chunks and a
    # BM25 keyword search's, merged by Reciprocal Rank Fusion (k = rag_rrf_k).
    # Off: the vector search alone, as before.
    rag_hybrid: bool = True
    rag_rrf_k: int = 60
    # B6: gpt-4o-mini reorders the first rag_rerank_pool candidates. Off until
    # research/rag_eval shows it helps (owner's choice 02/12/2026).
    rag_rerank: bool = False
    rag_rerank_pool: int = 12
    # G 2.3: the figure of the best hit goes into the answer call itself
    # instead of a separate inspect_figure call first (faster first word).
    # Off until tutor_eval (M14) shows it is as good.
    rag_figure_in_answer: bool = False

    # G 1.1 / 1.6 (documents processed from now on): "chars" = 500 characters,
    # 100 overlapping (as before); "sentences" = whole sentences packed up to
    # chunk_target characters. embed_title: the document's name is put in
    # front of each chunk for its embedding only (the stored text is not
    # changed). Chosen after research/rag_eval (M10); changing them only
    # affects a document when it is processed again.
    chunk_mode: str = "chars"
    chunk_target: int = 1000
    embed_title: bool = False

    # G 1.2: model and image detail of figure captions ("" = vision_model /
    # the API's default "auto"). Measured with grading_eval/doc_cost.py.
    caption_model: str = ""
    caption_detail: str = ""

    # G 6.1: model of each text step of exam grading ("" = exam_vision_model):
    # solving + the independent check of the key, and turning the readings
    # into questions. Models of the gpt-5 / o families get
    # max_completion_tokens, no temperature, and reasoning_effort below.
    exam_solve_model: str = ""
    exam_structure_model: str = ""
    reasoning_effort: str = "low"
    # G 6.3: a handwritten page sharper than what the API keeps (it shrinks a
    # page to about 768 x 1024) is read as a top and a bottom half instead.
    exam_split_pages: bool = False

    # Reviews (G 5.2): "fsrs" = FSRS-6 with default parameters
    # (app/services/forgetting.py); "ladder" = the old fixed ladder.
    review_model: str = "fsrs"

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
