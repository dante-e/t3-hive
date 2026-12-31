# Development

[Project overview](../README.md) · [User guide](guide.md)

## Test Hive

Use Python 3.11 or later.

1. Open a terminal in the project directory.
2. Create the `.venv` folder and install `requirements.txt`, as in the [project overview](../README.md#add-hive-to-a-project).
3. Run `python -m unittest` to run the tests.
4. Run `python smoke.py` to test the MCP server with a real client. This needs a T3 Code agent shell, because it uses the thread of that agent.

One test needs a local model and is skipped without it. See [Semantic matching](semantic-matching.md).

## Files

| File | Contents |
| --- | --- |
| `hive.py` | Commands, MCP server, and search in the T3 Code database |
| `hive_in.py` | Runs Hive for a project in another folder |
| `hive_share.py` | Findings, questions, and replies |
| `hive_ideas.py` | Ideas and their results |
| `hive_claims.py` | Claims |
| `hive_net.py` | Teams on several computers |
| `hive_state.py` | Files in `.hive` |
| `hive_auto.py`, `hive_delivery.py`, `t3_delivery.py` | Automatic delivery |
| `hive_rank.py`, `hive_semantic.py` | Order of findings |
| `benchmark.py` | Test of automatic delivery |

## How Hive finds teammates

T3 Code gives each agent a thread ID in `T3CODE_THREAD_ID`. Hive uses it to find the linked threads in `~/.t3/userdata/statev2.sqlite`. It opens this file as read-only. If T3 Code uses another folder, Hive reads `T3CODE_HOME`.

Do not put a thread ID in shared project settings. Each agent has its own.

## Related documents

- [Automatic delivery](automatic-delivery.md)
- [Design of automatic delivery](delivery-design.md)
- [Semantic matching](semantic-matching.md)
- [Marker checks](probes.md)
- [Test results](test-results.md)
