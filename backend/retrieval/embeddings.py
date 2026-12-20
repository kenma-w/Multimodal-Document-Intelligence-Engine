from pathlib import Path
from threading import RLock

import numpy as np


class Embeddings:
    def __init__(self, settings):
        self.settings = settings
        self.model = None
        self.model_lock = RLock()
        self.revision = None

    def get_model(self):
        with self.model_lock:
            if self.model is None:
                from huggingface_hub import try_to_load_from_cache
                from sentence_transformers import SentenceTransformer

                cache = self.settings.data_dir / "models" / "sentence-transformers"
                options = {"cache_folder": str(cache), "trust_remote_code": False, "device": "cpu"}
                try:
                    model = SentenceTransformer(self.settings.embedding_model, local_files_only=True, **options)
                except OSError:
                    model = SentenceTransformer(self.settings.embedding_model, **options)
                if not model.tokenizer.is_fast:
                    raise ValueError("The embedding model requires a fast tokenizer for source offsets.")
                if not Path(self.settings.embedding_model).is_dir():
                    cached = try_to_load_from_cache(self.settings.embedding_model, "config.json", cache_dir=str(cache))
                    if isinstance(cached, str) and Path(cached).parent.parent.name == "snapshots":
                        self.revision = Path(cached).parent.name
                self.model = model
            return self.model

    def signature(self) -> dict:
        model = self.get_model()
        return {"version": 2, "model": self.settings.embedding_model,
                "revision": self.revision, "dimension": model.get_embedding_dimension(),
                "max_seq_length": model.max_seq_length,
                "chunk_tokens": self.settings.chunk_tokens, "chunk_overlap": self.settings.chunk_overlap}

    def encode(self, texts: list[str]) -> np.ndarray:
        with self.model_lock:
            vectors = self.get_model().encode(
                texts, batch_size=32, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False,
            )
        vectors = np.ascontiguousarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or not np.isfinite(vectors).all():
            raise ValueError("Embedding generation returned invalid vectors.")
        return vectors
