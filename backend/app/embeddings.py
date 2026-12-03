"""Shared pinned E5 model for catalogue ingestion and API queries."""

from threading import Lock

MODEL = "intfloat/multilingual-e5-small"
MODEL_REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
MODEL_VERSION = f"multilingual-e5-small@{MODEL_REVISION}"


def embedding_model():
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL, revision=MODEL_REVISION, device="cpu",
                                model_kwargs={"use_safetensors": True})
    model.max_seq_length = 512
    return model


class QueryEncoder:
    def __init__(self):
        self.lock = Lock()
        self.model = None

    def __call__(self, text):
        with self.lock:
            if self.model is None:
                self.model = embedding_model()
            return self.model.encode(
                ["query: " + text], normalize_embeddings=True, show_progress_bar=False,
            )[0].tolist()
