# Automatic delivery plan

Keep passive Hive available. Give a running agent small, relevant pieces of peer evidence even if it never asks for them. Use project-local opt-in, read-only access to T3, and local commits only.

| Stage | Work | Acceptance check |
| --- | --- | --- |
| v0.2 | Inspect the installed host. Add a random marker probe, project hook setup, diagnostics and removal. Try a local fallback if trust or host support prevents delivery. | Try a fresh T3-managed zero-tool turn without putting the marker in the task. Distinguish discovery, execution and model visibility. |
| v0.3 | Resolve the current recipient and delegation run. Supply attributed evidence on prompt, after tools and at most once on Stop. | Exclude unrelated runs, projects, forks, self, drafts and missing or ambiguous identity. Never message idle threads. |
| v0.4 | Rank lexical and entity matches. Add optional local embeddings and durable, scoped novelty and cost limits. | Check offline operation, concurrency, repetition and cleanup. Cap each update at three findings and about 250 tokens, each turn at about 1,500. |
| v0.5 | Compare control, prompted passive retrieval and automatic delivery on complementary evidence. | Report quality, calls, overhead, timing and setup limits. Separate live agent evidence from fixtures. Document Windows and macOS workflows. |

Status on 2026-12-30. v0.2 to v0.4 are implemented and tested. v0.5 has a [live comparison](BENCHMARK.md) on Claude and one cross-provider check on Antigravity. Still open are a real peer finding delivered to Codex, live Codex hooks, live Stop and PostToolUse delivery to Claude, OpenCode and macOS.

Baseline on Windows, 2026-12-30. The original four unit tests and three real stdio MCP tool calls passed. T3 desktop reports 0.1.16 and Codex CLI reports 0.179.0 with hooks enabled. Project trust and review of individual hooks remain user decisions.
