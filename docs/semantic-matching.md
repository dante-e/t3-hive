# Semantic matching

[Project overview](../README.md) · [User guide](guide.md) · [Development](development.md)

Automatic delivery uses only Python's standard library by default. The ranker favors exact ticket numbers, file names, identifiers and uncommon shared terms. It takes a short passage near a matching entity and rejects mismatched numeric tickets before scoring. A second shared correlation ID can link tickets. Stop uses a stricter threshold. Repeated word sets, substantially overlapping observations, diagnostic markers and common instruction imitations are suppressed. None of these heuristics can prove a peer's statement true.

For paraphrases, Hive can encode the task and up to 24 candidate passages with a **local** BERT-style ONNX model, average the non-padding hidden states, normalize the sentence vectors and use cosine similarity. The optional path is limited to 96 word pieces per input, two CPU threads and one batch. Similarity alone needs 0.56, or 0.70 for Stop. These are heuristics for MiniLM. The startup and hook budgets, source scope and conflicting-ticket veto still apply. A missing or broken encoder falls back to lexical ranking at runtime. Installation checks the model before changing settings.

## Prepare once

Use the same interpreter for the optional dependencies, automatic delivery, MCP registration and any native adapters. Install on each machine or transfer the model and compatible dependency wheels to an offline computer. No download runs inside Hive. Treat the local model and tokenizer as trusted software. Do not use a hub ID or an unreviewed export.

These examples use [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41), an English model, at a pinned revision. The ONNX export must return token-level hidden states, not a pre-pooled sentence vector.

### Windows PowerShell, x64 with AVX2

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-semantic.txt
$base = 'https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41'
New-Item -ItemType Directory -Force .hive/minilm | Out-Null
Invoke-WebRequest -UseBasicParsing "$base/tokenizer.json" -OutFile .hive/minilm/tokenizer.json
Invoke-WebRequest -UseBasicParsing "$base/onnx/model_quint8_avx2.onnx" -OutFile .hive/minilm/model.onnx
Get-FileHash .hive/minilm/*
```

### macOS, Apple silicon

```sh
.venv/bin/python -m pip install -r requirements-semantic.txt
base=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
mkdir -p .hive/minilm
curl -fL "$base/tokenizer.json" -o .hive/minilm/tokenizer.json
curl -fL "$base/onnx/model_qint8_arm64.onnx" -o .hive/minilm/model.onnx
shasum -a 256 .hive/minilm/*
```

Check SHA-256 before loading. Pick a compatible ONNX export and runtime for other CPUs. Intel macOS may require an older runtime wheel.

| File | SHA-256 |
| --- | --- |
| tokenizer.json | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |
| x64 AVX2 | `b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21` |
| ARM64 | `4278337fd0ff3c68bfb6291042cad8ab363e1d9fbc43dcb499fe91c871902474` |

## Enable and verify

Use your venv Python in place of `python` below. Retain `--via both` or `--no-stop` if applicable. Reinstalling without `--semantic` resets to lexical ranking.

```sh
python hive.py auto install --via mcp --semantic .hive/minilm
python hive.py auto doctor
```

The diagnostic includes two cosine values. For an end-to-end local test, set `HIVE_TEST_MODEL` to the model directory and run `python -m unittest -v test_rank.RealOfflineEncoder`. The test blocks Python socket connections and compares a zero-keyword-overlap paraphrase with an unrelated distractor. On Windows x64 the downloaded model recovered the late-delivery finding that lexical matching missed. Model loading adds work to each new process. The model stays in memory only for that process. No embeddings or source text are cached by Hive.
