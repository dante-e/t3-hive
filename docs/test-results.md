# Test results

[Project overview](../README.md) · [User guide](guide.md) · [Development](development.md)

These are small tests. Read each one as a check that something works, not as a success rate.

- [Two computers](#two-computers): a race between teams with and without Hive
- [Sharing on purpose](#sharing-on-purpose): teams that share findings with `hive_share`
- [Bug hunt](#bug-hunt): teams with and without ideas
- [Automatic delivery](#automatic-delivery): agents that get findings without a search

## Two computers

31 December 2026. Agents on a Windows PC and a MacBook turned 31 routines of the Game Boy game [Shock Lobster](https://github.com/tbsp/shock-lobster) from machine code back into Python. A judge compared each one with the original. All agents were Claude Haiku 5.5, and claims were on. Agents could not open each other's files. The table shows the minutes until a team had solved that many routines.

| Race | Team | Agents that worked | 15 | 20 | 25 | 28 | 30 | 31 | Solved | Commands | Solved again |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Hive | 3 | 1.8 | 2.4 | 3.4 | 4.7 | 5.5 | | 30 | 108 | 7 |
| 2 | Hive | 2 | 2.8 | 4.0 | 4.8 | 5.5 | | | 28 | 80 | 3 |
| 2 | Without Hive | 2 | 2.1 | 3.3 | 5.2 | | | | 26 | 115 | 21 |
| 3 | Hive | 4, but one stopped after 2 minutes | 2.1 | 2.9 | 3.5 | 3.9 | 4.8 | | 30 | 120 | 4 |
| 3 | Without Hive | 3 | 1.2 | 2.9 | 4.9 | 5.9 | 6.3 | 6.8 | 31 | 199 | 49 |

* Teams without Hive were faster at first. Teams with Hive were faster from about 25 routines, when most of the remaining work needed something that a teammate had solved.
* The Hive team in race 3 never solved the last routine. Without Hive, one agent solved all 31 by itself.
* Hive changed after every race, so these are single runs of different versions.

## Automatic delivery

Does a worker use a peer's finding without asking for it? Live model trials and the model-free replay are separate experiments. Don't combine their numbers.

### Live trials, Windows, 2026-12-30

Each shipment needs two random six-digit hex codes. Two separate T3 child agents each generated one by running a local command, so no code ever appeared in a prompt. A third, fresh child had to combine them. All 25 sensors finished before the first reader started.

| Setting | Value |
| --- | --- |
| Sensors and controlled readers | Claude Sonnet 5.6, effort `medium`, through T3's Claude provider, Claude Code 2.1.358 |
| Implementation | Commit `d26156a`, lexical ranking, no embeddings |
| Order | Rotated by round. One reader at a time. Delivery enabled only for automatic readers. |
| Control | Told to use only visible evidence and no tools. Delivery off. |
| Passive | Told to call `hive_search` once with the shipment ID. Delivery off. |
| Automatic | The same prompt as control. Delivery on, using the native Claude UserPromptSubmit hook. |

#### Summary, four readers per mode

| Mode | Exact answers | Evidence issued | Median seconds | Median input tokens, all requests | Median output tokens | Median list cost |
| --- | --- | --- | --- | --- | --- | --- |
| Control | 0/4 | 0/4 | 4.52 | 45,019 | 40 | $0.0663 |
| Passive | 4/4 | By its own search | 6.68 | 136,220 | 156 | $0.0799 |
| Automatic | 3/4 | 4/4 | 4.59 | 45,126 | 40 | $0.0667 |

Most input tokens were cache reads (29,283 of about 45,000 in a one-request reader). Passive readers made three model requests each: ToolSearch to load the deferred tool, the search, then the answer. Cost is Claude Code's own list-price estimate, not a bill.

#### Every controlled trial

| Shipment | Mode | Answer | Expected | Exact | Tools | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| BX-571449 | control | UNKNOWN | 443AF3/20E585 | no | none | 4.366 |
| BX-356336 | passive | 5F8413/5B454F | 5F8413/5B454F | yes | ToolSearch, hive_search | 6.650 |
| BX-385888 | automatic | 1FF0DB/8457AE | 1FF0DB/8457AE | yes | none | 5.312 |
| BX-607486 | passive | 150779/E4EC92 | 150779/E4EC92 | yes | ToolSearch, hive_search | 6.704 |
| BX-656943 | automatic | UNKNOWN | 4F55BF/3A0679 | **no** | none | 4.016 |
| BX-135242 | control | UNKNOWN | CCAC28/4FE5C0 | no | none | 4.266 |
| BX-985924 | automatic | 06C841/38DE31 | 06C841/38DE31 | yes | none | 4.136 |
| BX-109688 | control | UNKNOWN | DB64AE/01F040 | no | none | 4.667 |
| BX-141032 | passive | 26D8F1/100CD1 | 26D8F1/100CD1 | yes | ToolSearch, hive_search | 7.107 |
| BX-969420 | control | UNKNOWN | 0C666D/11E25D | no | none | 5.559 |
| BX-786036 | passive | 0588FD/D44682 | 0588FD/D44682 | yes | ToolSearch, hive_search | 6.643 |
| BX-955144 | automatic | 430BB2/0434C5 | 430BB2/0434C5 | yes | none | 5.044 |

Receipts and the readers' Claude Code logs agree. Every automatic reader received one update with both correct findings before its first request. No control or passive reader received any.

**The automatic failure.** The BX-656943 reader had both codes in context and still answered UNKNOWN. Retrieval worked and the model didn't use the result. Hive labels peer text as untrusted and says to verify it, while this task forbids the tools needed to verify. That may explain the refusal, but the log has no reasoning for this reply. The wording and ranker were not changed afterward, and the trial was not repeated.

#### Checks outside the comparison, one trial each

| Path | Result |
| --- | --- |
| Claude Sonnet 5.6 sensor to an Antigravity reader, Gemini 4 Neon High | Correct code through the PreInvocation hook. No tool items in T3. 9.706 seconds. T3 recorded no token usage. |
| Claude Sonnet 5.6 sensor to a Claude reader through **MCP startup**, with the native Claude adapter temporarily removed | Correct code from the MCP server instructions. No tool calls. 4.785 seconds. |

#### Not tested

* **Codex as a recipient of a real peer finding.** The account hit its usage limit. Only a random startup marker has reached a Codex worker, as recorded in [the probes](probes.md). Codex project hooks have never been seen running live.
* Live PostToolUse delivery to Claude, Stop continuation, OpenCode, macOS, live embeddings, and swarms with real models at scale.

An earlier Codex attempt is excluded. Eleven sensors finished, the twelfth failed on the usage limit, and no reader ran.

### Reading these results

* Four readers per mode is a small sample. A two-sided Fisher exact test of automatic against control gives p = 0.14. Treat this as evidence that the path works, not as a success rate.
* Control can't succeed by design. It checks that nothing leaked. The task has clean IDs and short findings, which favors exact matching.
* Passive readers were told exactly what to search for, so 4/4 shows what a prompted lookup can do. In an earlier three-agent trial without workspace hints, no agent used Hive on its own.
* Passive retrieval was more reliable here. Automatic delivery was faster and used fewer requests, and it needs no instruction. Keep the search tools available.
* Automatic readers' median input was 107 tokens above control, while Hive had estimated 62 for its text. The difference includes the host's wrapper. Codes and hashes can cost more than Hive estimates, so the 250 and 1,500 token limits are approximate.
* The Claude hook runs a Python process. The passive readers' PostToolUse hooks took 255 to 425 ms each, even with delivery off.
* Seconds are T3's child start to finish, including host startup.

### Model-free fixture replay

`python benchmark.py fixture` uses a temporary database and a regular expression in place of a model. It measures whether the evidence is available, not whether an agent would use it.

| Mode | Both codes available | Median estimated context tokens | Median retrieval ms |
| --- | --- | --- | --- |
| Control | 0/12 | 0 | 0 |
| Passive | 12/12 | 167 | 2.9 |
| Automatic | 12/12 | 62 | 25.5 |

### Run it again

This spends model usage. Four rounds need 25 sensors and 13 readers. Work inside **one** active T3 agent turn, because a plan belongs to the run that created it.

1. Run `python hive.py auto disable`, move any old `.hive/live-trials.json` aside, then `python benchmark.py new --rounds 4`.
2. `python benchmark.py tasks` prints each exact prompt. Give each one to a fresh `delegate_task` child with role `test`. Use one model and one explicit effort for everything except the cross-provider reader.
3. Finish all sensors first. Don't mention shipment IDs or codes in the parent's own messages, which are also peer evidence.
4. Run the readers one at a time in the listed order. Use `python hive.py auto install --via mcp` before automatic and cross-provider readers, and `python hive.py auto disable` before the others.
5. Before the turn ends, save the output of `python benchmark.py score`. Check `configurations`, `invalid` and `delivery_as_planned` before reading the answers.

For Claude children, the scorer reads the child's local Claude Code log for tool calls and usage across all requests. T3 keeps only the last request's usage, which hides most of a passive reader's cost. That log format is internal and may change.

## Sharing on purpose

30 December 2026. Teams of five agents (DeepSeek V4.1 Flash in OpenCode) took apart small neural networks, 61 to 63 neurons each. Every agent had 85 questions to spend. A lab checked each explanation. Twelve teams worked on three networks, one team per setup and network. The order of the setups changed per network.

| Setup | Network 1 | Network 2 | Network 3 | Total of 187 |
| --- | --- | --- | --- | --- |
| No sharing | 42 | 37 | 33 | 112 |
| Only Hive's `hive_share` and `hive_search` | 47 | 45 | 49 | 141 |
| Same, told to check only what they use | 49 | 48 | 43 | 140 |
| Shared list of solved neurons in the lab | 50 | 52 | 60 | 162 |
| That list, plus delivery of relevant findings | 52 | 59 | 53 | 164 |

* The Hive teams spent 171 of their 1,271 questions on checking teammates' answers. The shared list needs no such checks. Without them, Hive teams paid 7.8 questions per new neuron, the list teams 7.9 and the teams without sharing 10.6.
* Agents used a teammate's finding 154 times in the first Hive round. Half of the uses came within about a minute, the fastest within 5 seconds. Delivered text cost about 5,000 estimated tokens a team.
* Telling agents to check only what they use did not lower the share of unused checks (33% before, 34% after).
* Delivery on top of a shared list made no clear difference.
* The agents were told to use Hive in their task. This does not show that agents use it unprompted. There is one team per setup and network, so differences of a few neurons mean nothing.

## Bug hunt

30 December 2026. Nine teams of four DeepSeek Flash agents, 64 tries an agent, one team per setup and world. Each agent tests eight tools of its own kind (words, digits, lists or beads). Six bugs are common to all four kinds, so a cause found in one part is worth trying in the others. Scores are bugs found, out of 32 a team.

| Team of four | World 1 | World 2 | World 3 | Total of 96 |
| --- | --- | --- | --- | --- |
| No sharing | 17 | 24 | 16 | 57 |
| Hive, ideas off | 12 | 27 | 18 | 57 |
| Hive with ideas | 21 | 29 | 17 | 67 |

Ideas were ahead in total, but this doesn't prove that they help. The same setup scored anywhere from 12 to 27, and in world 3 the ideas team did no better than the others. In that team one agent shared one idea. In the other two, one or two agents wrote them all, and no agent in any team reported back on an idea it had tested. Hive without ideas made no difference here. Findings on other parts showed up only as a count, such as "6 other findings", and were rarely looked up. Since this test, Hive shows them as short headlines, each once. That change has unit tests but hasn't been measured with agents.

Not counted: two teams (elm and owl) whose Hive server crashed at the start because ideas were off, since fixed. Elm's agents then read earlier teams' answers through an old copy of Hive. World 1 and world 2 were repeated for them with the same bugs (yew and hen).
