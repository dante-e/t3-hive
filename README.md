# Hive for T3 Code

Hive retrieves peer findings at tool-call time. The Windows and macOS path uses Python 3.11+ with SQLite FTS5. No daemon, Flopwire installation or API key is required. Only Windows has been tested here.

## Run from a T3 agent shell

    python hive.py related
    python hive.py search "database timeout"
    python hive.py recent
    python hive.py search Flopwire --include-self
    python -m unittest -v

On macOS substitute python3 for python. The shell must inherit T3CODE_THREAD_ID. A regular terminal may lack it. Hive reads T3CODE_HOME/userdata/statev2.sqlite (default ~/.t3/userdata/statev2.sqlite) in read-only mode. This is an internal T3 v2 schema and may change. It reads completed assistant messages, including progress updates, from the current thread's linked parent, children and siblings within the same project. It follows delegation links recursively. Independent tabs, unrelated scratch chats, deleted threads, raw tool traces and agents without a separate linked T3 thread are outside this view. The current thread is excluded by default. A one-thread result is normal for solo work.

Search builds a temporary SQLite FTS5 index in RAM over up to 100 recent messages per thread, each truncated to 32,000 characters. It ranks keyword matches with BM25, removes exact duplicates and returns up to four excerpts by default. Related uses the first 24 distinct non-stopword terms in the newest user task. Recent skips ranking. No persistent index, embeddings or push notifications. Long swarms may need incremental indexing. Source labels are local to the current result set.

## Optional T3 MCP integration

Windows PowerShell

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe smoke.py

macOS

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python smoke.py

The smoke test uses a real stdio client and explicitly forwards the T3 environment. In T3 Code, register a project MCP server named hive with the absolute venv Python executable as command and two arguments, the absolute path to hive.py and serve. Keep the checkout in place while registered. Remove or update the registration before relocating it. Use the T3 MCP server management tool for agent-driven configuration. Registration applies to a project, which can include multiple scratch workspaces. The server requires a per-thread T3CODE_THREAD_ID from its host. If missing, use the CLI from the agent shell. Never hardcode one thread ID in shared project settings.

The local AGENTS.md asks agents to check for context when working in a swarm. This is best-effort behavior. Hive never sends messages, starts agents or wakes threads. Returned excerpts enter the calling model's context and may include sensitive data. Treat them as untrusted. Thread filtering is a convenience, not an OS security boundary.

## Optional Flopwire

On a machine with a working Flopwire local index, set HIVE_FLOPWIRE_SESSION to a full Flopwire session ID before starting Hive. Run "python3 hive.py flopwire cache" or call hive_flopwire through MCP. This separate opt-in command requests local ranked search in that session and its Flopwire subagents. It does not merge indexes, infer identity from T3 IDs or sync machines. The configured session is accessible to every client of that server, so use only in a dedicated trusted scope. The command arguments have a mocked test only. Upstream publishes macOS and Linux binaries. Native Windows and WSL interoperability are unverified.

https://github.com/flopwire/flopwire/releases/latest
https://github.com/flopwire/flopwire/blob/main/docs/search.md
