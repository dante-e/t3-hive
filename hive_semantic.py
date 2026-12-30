"""Optional CPU sentence embeddings. Read a trusted local export, never a hub ID."""
from functools import lru_cache
from pathlib import Path

MAX_SEMANTIC = 24
MAX_PIECES = 96


@lru_cache(maxsize=1)
def _model(directory):
    root = Path(directory)
    tokenizer = root / "tokenizer.json"
    model = root / "model.onnx"
    if not root.is_absolute() or not model.is_file() or not tokenizer.is_file():
        raise ValueError("Choose a local directory with tokenizer.json and model.onnx")
    import onnxruntime as ort
    from tokenizers import Tokenizer

    encoder = Tokenizer.from_file(str(tokenizer))
    encoder.enable_truncation(max_length=MAX_PIECES)
    encoder.enable_padding()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    runtime = ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])
    return encoder, runtime


def similarities(directory, query, passages):
    """Cosines against the query using attention-mask mean pooling and L2 normalization."""
    if not passages:
        return []
    if len(passages) > MAX_SEMANTIC:
        raise ValueError("Too many passages for one hook")
    encoder, runtime = _model(directory)
    import numpy as np

    texts = [query[:2048], *(p[:900] for p in passages)]
    encoded = encoder.encode_batch(texts)
    columns = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}
    feed = {field.name: np.asarray([getattr(item, columns[field.name]) for item in encoded],
                                   dtype=np.int64) for field in runtime.get_inputs()}
    output = runtime.run([runtime.get_outputs()[0].name], feed)[0]
    mask = feed["attention_mask"][:, :, None].astype(np.float32)
    if output.ndim != 3 or output.shape[:2] != mask.shape[:2]:
        raise ValueError("Expected token-level hidden states")
    vectors = (output * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(lengths).all() or (lengths <= 0).any():
        raise ValueError("Invalid local embedding")
    vectors /= lengths
    return (vectors[1:] @ vectors[0]).tolist()


def check(directory):
    values = similarities(directory, "A puppy plays in a yard.",
                          ["A young dog is playing outdoors.", "The compiler reported a syntax error."])
    if values[0] <= values[1] or values[0] < 0.4:
        raise ValueError("The local encoder failed a sentence-similarity sanity check")
    return {"related_cosine": round(values[0], 3), "unrelated_cosine": round(values[1], 3)}
