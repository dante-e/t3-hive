# Automatic delivery

[Project overview](../README.md) · [User guide](guide.md) · [Development](development.md)

Ask T3 for a task with linked workers. When one worker posts a finding in a progress message, Hive can pass a short excerpt to another worker on its next supported opportunity. You don't have to mention Hive in the task. There is no messaging bot, extra application or scheduled job. Independent tabs aren't members of a swarm.

T3 supplies the thread relationships and evidence. The host decides when it accepts extra context. The same Python delivery engine selects excerpts, applies budgets and tracks prior deliveries for all the adapters.

| Agent in T3 | When a finding can arrive | Windows checks |
| --- | --- | --- |
| Codex | At fresh MCP startup. Optional reviewed Codex project hooks also cover prompt, post-tool and stop events. | A live worker returned a fresh MCP marker. A real peer finding is untested. Project hooks weren't active here. |
| Claude Code | UserPromptSubmit, PostToolUse and optionally Stop. MCP startup is also supported by this client. | Live Sonnet workers received real findings through UserPromptSubmit in 4 of 4 trials and used them in 3. One used a finding from MCP startup. See [the benchmark](test-results.md). |
| Antigravity CLI / ACP | PreInvocation before model requests and optionally Stop | One Gemini worker used a real finding from a Claude worker. In the probe, Gemini returned the native marker. The MCP server started, but the worker didn't report its MCP marker. |
| OpenCode 1.x | Optional experimental chat system transform before model requests | JavaScript bridge exercised locally with Node and a fixture. No live-provider claim. |
| Other T3 providers | The project MCP server can supply startup context where the host starts the server per thread and exposes its instructions. | Check with a probe. Some providers defer startup, cache or suppress instructions, or lack MCP support. |

A startup-only worker cannot see findings created after its model request began. Stop can request one additional pass on a live turn when fresh evidence qualifies. It may use more model tokens. No adapter sends a user message through T3 or wakes a finished run. Some providers show hook feedback in their transcript. The hooks never modify approval decisions or replace tool output.

If a delivered excerpt is too short, the recipient can use the full bracketed citation as the `hive_search` query, for example `[ad53b524/31e25b2b42]`. Hive rechecks the live delegation, the delivery receipt and the original assistant message. It can expand up to 4,096 characters in the 256 most recent completed assistant messages of that worker run. Missing or stale citations return no hits.

## Setup in a fresh checkout

Use the Hive folder as a T3 project root. Create the Python environment as in [the README](../README.md#add-hive-to-a-project). Then add a project MCP server named `hive` in T3, with the venv Python as its command and two arguments, the absolute path to `hive.py` and `serve`. Install on each machine locally. Keep the checkout path stable. On Windows use the virtual environment's Python.

```powershell
.\.venv\Scripts\python.exe hive.py auto install --via mcp
.\.venv\Scripts\python.exe t3_delivery.py install claude antigravity
.\.venv\Scripts\python.exe t3_delivery.py doctor
```

On macOS the equivalents are

```sh
.venv/bin/python hive.py auto install --via mcp
.venv/bin/python t3_delivery.py install claude antigravity
.venv/bin/python t3_delivery.py doctor
```

The first command activates automatic delivery for the project, including MCP startup. The second installs the named native adapters. Use only the providers you want. Add `--no-stop` on both install commands to avoid continuation. For optional Codex command hooks choose `--via both` and review project and hook trust in Codex. An active adapter on one provider doesn't grant trust in another.

For OpenCode 1.x only, run `python t3_delivery.py install opencode` using the same virtual environment. This creates a local plugin for the experimental `experimental.chat.system.transform` API. OpenCode 2 uses a different plugin API. No global plugin or npm installation is required by Hive.

Review generated project commands before trusting them. Restart the provider session in T3 after configuration. On T3 versions with lazy MCP startup, choose **Start with every session** for the project's Hive server in Settings → Tools when relying on startup delivery. A configured hook in the doctor report means its definition exists. Run [a marker check](probes.md) to verify model visibility. Probe mode never looks up peer content. Only test one recipient at a time, since the next probe replaces the previous probe record.

## Use this checkout for another project

You don't need a copy of Hive in each project. `hive_in.py` takes the absolute T3 project folder first and runs Hive from this checkout. Use forward slashes or quote the path if it has spaces.

```powershell
.\.venv\Scripts\python.exe hive_in.py C:/work/my-app auto install --via mcp
.\.venv\Scripts\python.exe hive_in.py C:/work/my-app adapters install claude antigravity
.\.venv\Scripts\python.exe hive_in.py C:/work/my-app adapters doctor
```

On macOS use `.venv/bin/python` and a path such as `/Users/me/my-app`. Then add a project MCP server named `hive` in T3 for that project, with the venv Python as its command and three arguments, the absolute path to `hive_in.py`, the project folder and `serve`.

Settings, receipts and hook files are created in the selected project. Each project keeps its own on/off switch and only sees its own swarms. Hive ignores its `.hive` folder for Git. The provider hook files have paths from this machine, so keep them out of commits. The installer names any that Git would pick up. To undo it, run `adapters disable claude antigravity`, then `auto disable`, with the same launcher and project folder.

A T3 worktree is a separate folder. Hook files aren't copied there and the native hooks only accept events from inside the project folder. Startup delivery through MCP doesn't have that folder check, but it hasn't been tried in a worktree.

## Scope and privacy

* T3 app-owned workers have distinct thread IDs. Native in-process subagents without a unique T3 binding aren't separate recipients. Project hooks require an active provider binding in this T3 project. A conflicting thread ID, ambiguous session or missing database yields no context.
* The installed interpreter and hook scripts use absolute local paths. Adapter manifests and probe records stay in `.hive/`. Use the same paths to uninstall before moving the checkout. Generated provider settings are local and ignored by this repo. They aren't copied by Git into a different worktree.
* A peer excerpt enters the receiving model's context. In mixed-provider swarms this can send text from one provider to another. Use linked workers only with providers authorized for that task. Treat peer text as untrusted evidence. Verify it before acting.
* Before scoring an automatic update, Hive drops observations containing obvious credential literals such as a bearer header, private key header or API key assignment. This heuristic can miss sensitive data and can suppress harmless examples. It doesn't redact manual searches or make a mixed-provider swarm safe for secrets.
* Failure to get context should leave the agent free to continue. The adapter returns empty JSON for invalid payloads. It doesn't execute peer text, request tool access, alter provider trust, or write to T3's database.

## Disable or remove

Use `python hive.py auto disable` for the common off switch. Set `HIVE_DISABLED=1` in a host process to suppress automatic retrieval in that process. Already-delivered context remains visible to existing sessions. Start a fresh session for a clean test.

Run `python t3_delivery.py disable claude antigravity opencode` to remove the local adapters. The installer preserves unrelated JSON entries in `.claude/settings.local.json` and `.agents/hooks.json`. It refuses to overwrite a modified managed entry or another plugin at `.opencode/plugins/hive.js`. If you changed a managed entry, use the common off switch and review that entry before removing it. Passive Hive tools remain available while the MCP server stays registered.

## References

See [T3 agent tools](https://t3.codes/docs/tools), [Claude Code hook events](https://code.claude.com/docs/en/hooks), [Antigravity CLI hooks](https://antigravity.google/docs/hooks/?tab=cli), [Codex hooks](https://developers.openai.com/codex/hooks/), and [OpenCode plugin API migration](https://opencode.ai/docs/build/plugins/migrate-v1).
