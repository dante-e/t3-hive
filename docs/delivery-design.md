# Design of automatic delivery

[Project overview](../README.md) · [User guide](guide.md) · [Development](development.md)

The project MCP process supplies one short snapshot during initialization. It can reach a fresh agent before a tool call. It cannot push another update after initialization, and clients may cache it. Only enable it on a host that creates a separate server per T3 thread. Use [native T3 adapters](automatic-delivery.md) or the reviewed Codex command hooks to refresh during a turn. A configured native adapter for Claude, Antigravity or OpenCode gets priority over MCP startup, so an unseen startup result cannot consume that recipient's evidence.

The shared entry point is `hive_delivery.deliver(current=thread_id, query="", event="startup", path=DB, root=ROOT)`. The return value is a bounded string of untrusted evidence or an empty string. It never calls back into T3. A supplied query augments the actual task. It cannot select another project, thread or run. The installation must be enabled in that checkout. Command hooks fail open on malformed input and on database, identity or state failures.

## Scope

1. Resolve a T3 thread directly for any provider. A Codex hook also needs a unique matching active native session, with no conflicting T3 environment ID. Ignore native subagent events. For PostToolUse and Stop the native turn ID must match an active T3 provider turn.
2. Require one active run, an undeleted and unarchived T3 project whose workspace root is this installation, and the run's own user message. Read the v2 projection in a single SQLite read-only transaction. Never guess from a similar prompt, another project or the most recently active thread.
3. Follow explicit app-owned delegation edges belonging to the same job. Require a matching parent, project and subagent lineage. A job covers several runs of a thread: a run that T3 or another agent started continues the job, and so does a message from the user while the lead's agents still work, or a turn in which the lead sends one of them back. A completed sibling stays eligible. The parent run may have ended: a lead often starts its workers and ends its turn. The receiving worker itself must be running. Other jobs of the lead, other named squads, turns that the user typed in a child's own tab, deleted or archived tabs, forks, private user prompts, tool traces and streaming assistant messages are excluded. Passive MCP still offers its original broader historical search.
4. Only a calling process can consume evidence. No watcher, messages, new turns or polling. Stop is limited to fresh relevant peer updates while the run is active. Codex receives a single continuation request at most, and only when the host says it has not already continued. Use `--no-stop` to omit it.

## Receipts and provenance

Source labels are short SHA-256 prefixes for the source thread and run, then the source thread and message ID. They are stable for that finding. Text is quoted as JSON after an explicit untrusted-data warning. Treat it as an observation to verify. A peer can be mistaken, malicious or contain sensitive data. This boundary is an aid to the model, not a security guarantee.

A separate, ignored `.hive/receipts.sqlite3` contains scoped hashes, word fingerprints, timestamps, event types and estimated costs. The receipts store no prompts, excerpts or model vectors. The same file holds the findings that agents shared with `hive_share` and their latest questions, as plain text. An immediate SQLite transaction serializes duplicate and budget checks across processes. A receipt means Hive issued the update. There is no model acknowledgment, and a client discarding context can still consume the receipt. The T3 run is the shared turn budget, so new Codex turn IDs cannot reset Stop. The default limits are three findings, about 250 tokens per update and 1,500 per run. The MCP path also fits the first 245 characters on one line. These are estimates, not an exact tokenizer. Text full of codes or hashes can cost more. In [live trials](test-results.md) an update estimated at 62 tokens added about 107, including the host's wrapper.

Replies of Hive's own tools have a separate budget: about 450 tokens a reply and 6,000 unrequested tokens a run.

Old receipts, shared findings and questions expire after seven days on delivery or with `python hive.py auto clean`. Use `python hive.py auto clean --all` between trials, after agents finish. This also deletes the recorded probe values and resets deduplication and budgets. Neither cleanup mode alters T3. Disabling delivery preserves receipts. Context already sent may remain in the host's conversation or provider logs.
