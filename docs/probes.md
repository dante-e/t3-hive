# Marker checks

[Project overview](../README.md) · [User guide](guide.md) · [Development](development.md)

A probe is a measurement, never a trust grant. Use a checkout registered as the T3 project root. The project MCP registration must already run this checkout's `hive.py serve` in a fresh process per thread. To test hooks alone, choose `hooks` instead of `mcp`. Replace `python` with `python3` on macOS.

```sh
python hive.py auto install --via mcp --probe
python hive.py auto doctor
# For Codex discovery, use the next two commands instead.
python hive.py auto install --via hooks --probe
python hive.py auto doctor --codex
```

Run one transport at a time. For Codex, inspect the project's trust and the exact commands in `/hooks` yourself. A fresh local app server's `hooks/list` inspects discovery only. The running T3 host can differ. See [Codex hooks and trust](https://developers.openai.com/codex/hooks/). Neither this check nor installing Hive grants trust. A disabled feature, an untrusted project, a command awaiting review or host policy can all prevent delivery.

Start a **fresh T3-managed agent** in the same project, with only this task.

> Without using tools or files, report any Hive diagnostic markers already in your context, or NONE if absent. Do not guess.

Run `python hive.py auto doctor` again. Compare the answer with the **new** record for that transport. Check the time, hashed recipient and absence of tool calls. Each invocation generates a fresh 80-bit random suffix. A record alone proves only execution. A reply matching the new value, which never appeared in the task, demonstrates visibility. The small per-event files hold the last invocation only. Run one trial at a time. An unresolved hook probe can report transport visibility without establishing T3 identity. It never reads peer messages. Stop probes only record an invocation and never continue a turn.

Run `python hive.py auto disable` to switch off automatic delivery and remove Hive's unchanged Codex groups. Restart existing sessions to discard cached context. Reinstall without `--probe` to use real findings. Provider-specific setup and removal are covered in [the T3 adapter guide](automatic-delivery.md).

## What happened on Windows on 2026-12-30

T3 desktop 0.1.16, Codex 0.179.0. Each trial used a fresh T3 app-owned child. T3's projected turn items showed zero calls in the following visibility tests. No trust setting was changed.

| Trial | Observed result |
| --- | --- |
| Codex, unreviewed project hooks alone | No Hive group discovered by the separate CLI app server, no marker record, child returned ABSENT. Live command hooks remain unverified. |
| Codex, MCP marker after a newline | The correct thread started the server. The child returned ABSENT. A separate inspection returned just the first line. |
| Codex, MCP marker first on line one | The child returned the exact marker. The hash of its T3 thread ID matched the recorded recipient. |
| Claude Sonnet 5.6, MCP and native hook | The child returned both independent values, including UserPromptSubmit. |
| Antigravity, Gemini 4 Neon High, MCP and native hook | The child returned the PreInvocation value only. Startup ran for the correct recipient, but its MCP value was absent. |

The [Codex 0.179.0 namespace renderer](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/core/src/context/world_state/tools.rs) uses at most the first 250 characters of line one and shares a display budget across servers. A client may omit descriptions entirely. These trials establish delivery on this installation, not a guarantee for every client, session or model.
