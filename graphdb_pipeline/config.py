"""Input values the notebook assigns before it calls the pipeline modules."""
import os

CORPUS_DIR = None
PAGE_IMAGE_DIR = None
EFFICIENCY_ACCURACY_TOLERANCE_PP = None
FX_RATES_PATH = None
IN_COLAB = None
KUZU_DB_PATH = None
OLLAMA_BASE_URL = None
OLLAMA_EMBED_MODEL = None
OLLAMA_MODEL = None
OLLAMA_REQUEST_TIMEOUT_SECONDS = 600
INFERENCE_BACKEND = "transformers"
EMBEDDING_BACKEND = "transformers"
TRANSFORMERS_MODEL_ID = "google/gemma-4-E4B-it"
TRANSFORMERS_EMBEDDING_MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
TRANSFORMERS_EMBEDDING_DEVICE = None
RETRIEVAL_NUM_CTX = 32768
ENSEMBLE_EXTRACTION_PASSES = int(os.environ.get("V5_ENSEMBLE_EXTRACTION_PASSES", "1"))
EXPERIMENTAL_AWARD_EXTRACTION = os.environ.get("V5_EXPERIMENTAL_AWARD_EXTRACTION") == "1"
MAX_EVIDENCE_CHARS_PER_CALL = int(os.environ.get("V5_MAX_EVIDENCE_CHARS_PER_CALL", "18000"))
MAX_GENERATION_TOKENS = int(os.environ.get("V5_MAX_GENERATION_TOKENS", "2400"))
MODEL_CACHE_DIR = None
LOAD_MODEL_IN_4BIT = True
PLAIN_OVERFLOW_FRACTION = None
PLAIN_TEXT_NUM_CTX = None
VECTOR_BATCH_SIZE = None
VECTOR_COLLECTION_NAME = None
VECTOR_QUERY = "Decide whether this filing reports a qualifying order received by the listed company. Find the award stage, stated order value, and primary execution or completion period. Exclude capacity, tariffs, O&M, warranty, and contract or PPA tenure."
