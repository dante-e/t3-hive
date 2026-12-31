# Hive for T3 Code

Hive lets linked T3 workers use each other's findings while they work. An agent shares a finding with one call, and the reply brings what its teammates found that matters to it. This works with any model that can call a tool. You can also opt in to [automatic delivery](#automatic-delivery) between tool calls. The Windows and macOS path uses Python 3.11+ with SQLite FTS5. No daemon, Flopwire installation or API key is required. Only Windows has been tested here.

## Sharing

* `hive_share(about, finding, status, next, idea)` saves one finding as proven, a hunch, a dead-end or an alert. `next` says what the agent does next. An alert is something that spoils a teammate's work, such as an outdated file, and everyone hears it first.
* `hive_search(query)` asks what teammates know. When nobody knows yet, Hive keeps the question and answers it in a later reply.

Every reply can add up to three findings that are relevant to the agent's latest questions and plans. It never repeats one, and it leaves out hunches that their author has settled since. It also says when a teammate is on the same subject. A long finding arrives shortened, and a search for its exact name returns all of it.

### Ideas

A finding such as "kubectl prints /home/alice/.kube/config" only helps whoever works on kubectl. The reason behind it, "errors print a path with the username", can be tested anywhere. So a finding can carry an `idea`. Hive numbers it, gives it to every teammate once, and collects where it held and where it failed. `hive_recent` shows who had it first, who found it independently, who found it after hearing the idea, and who hasn't tested it. Factories do the same: when one plant finds a problem, the others check for it too.

In a first test ideas were ahead (67 of 96 bugs, against 57 without them), but scores varied too much to be sure. See [docs/BENCHMARK.md](docs/BENCHMARK.md).

When nothing new matches what an agent works on, a reply shows short headlines of what teammates found on other subjects, each once, since the same may hold in its own part.

To switch ideas off, put `"ideas": false` in the project's `.hive/automatic.json`.

### Who is in a team

A team is a lead and the agents it started for one job. The job goes on when the lead wakes up, when it sends an agent back for another round, and when you write to the lead while its agents still work. A new request after that starts a new team. A lead that runs two teams at once can keep them apart by starting their titles with a name, such as `[blue] Databases` and `[red] Databases`. A direct question also covers earlier teams of the same chat.

Turn Hive on or off for one project with

    python hive_in.py ABSOLUTE_PROJECT_FOLDER on
    python hive_in.py ABSOLUTE_PROJECT_FOLDER off

"on" prints the MCP server entry to register in T3 for that project. An agent can do that for you. If you use OpenCode, "on" also adds a small plugin to the project's .opencode folder, because OpenCode does not tell Hive which agent is calling.

In [a test with 60 DeepSeek agents](docs/BENCHMARK.md#sharing-on-purpose), teams that could only talk through Hive solved 141 of 187 puzzles, against 112 for teams without any sharing. A shared list built into the task itself did better still, with 162.

Shared findings stay in the project's .hive folder for up to seven days. Hive replaces what looks like a password or key with [...], and refuses text that looks like an instruction to other agents.

## Run from a T3 agent shell

    python hive.py share "uploads over 8 MB time out" --about upload.py --status proven --next retry.py
    python hive.py related
    python hive.py search "database timeout"
    python hive.py recent
    python hive.py search Flopwire --include-self
    python -m unittest -v

On macOS substitute python3 for python. The shell must inherit T3CODE_THREAD_ID. A regular terminal may lack it. Hive reads T3CODE_HOME/userdata/statev2.sqlite (default ~/.t3/userdata/statev2.sqlite) in read-only mode. This is an internal T3 v2 schema and may change. It reads completed assistant messages, including progress updates, from the current thread's linked parent, children and siblings within the same project. It follows delegation links recursively. Independent tabs, unrelated scratch chats, deleted threads, raw tool traces and agents without a separate linked T3 thread are outside this view. The current thread is excluded by default. A one-thread result is normal for solo work.

Search builds a temporary SQLite FTS5 index in RAM over up to 100 recent messages per thread, each truncated to 32,000 characters. It ranks keyword matches with BM25, removes exact duplicates and returns up to four excerpts by default. Related uses the first 24 distinct non-stopword terms in the newest user task. Recent skips ranking. Passive search has no persistent index, embeddings or push notifications. Long swarms may need incremental indexing. Source labels are local to the current result set.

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

## Automatic delivery

Automatic delivery is off until you enable it for this checkout. It puts up to three short, attributed peer findings into a running worker's context, with no search or tool call by the worker. Set up the MCP integration above first, then run

    .\.venv\Scripts\python.exe hive.py auto install --via mcp
    .\.venv\Scripts\python.exe t3_delivery.py install claude antigravity

On macOS use .venv/bin/python. Turn it off with "python hive.py auto disable" and inspect it with "python hive.py auto doctor".

On Windows, live workers on Claude Sonnet 5.6 received the right evidence in 4 of 4 automatic trials and answered correctly in 3. Prompted search scored 4 of 4, and no Hive scored 0 of 4. One Antigravity worker also used a finding from a Claude worker. Codex has received only a test marker so far, not a real finding. These are small samples. See [the benchmark](docs/BENCHMARK.md).

* [Provider setup, privacy and removal](docs/T3.md)
* [How scope, receipts and budgets work](docs/DELIVERY.md)
* [Check that a marker reaches your agent](docs/PROBES.md)
* [Optional offline semantic matching](docs/SEMANTIC.md)

## Optional Flopwire

On a machine with a working Flopwire local index, set HIVE_FLOPWIRE_SESSION to a full Flopwire session ID before starting Hive. Run "python3 hive.py flopwire cache" or call hive_flopwire through MCP. This separate opt-in command requests local ranked search in that session and its Flopwire subagents. It does not merge indexes, infer identity from T3 IDs or sync machines. The configured session is accessible to every client of that server, so use only in a dedicated trusted scope. The command arguments have a mocked test only. Upstream publishes macOS and Linux binaries. Native Windows and WSL interoperability are unverified.

https://github.com/flopwire/flopwire/releases/latest
https://github.com/flopwire/flopwire/blob/main/docs/search.md
