# T3 Hive user guide

[Project overview](../README.md) · [Test results](test-results.md) · [Development](development.md)

The commands in this guide use `python`. Use the Python from the `.venv` folder: `.\.venv\Scripts\python.exe` on Windows, or `.venv/bin/python` on macOS.

## Install Hive on macOS

```sh
git clone https://github.com/dante-e/t3-hive.git
cd t3-hive
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python hive_in.py /Users/me/my-app on
```

Then add the MCP server in T3 Code, as in the [project overview](../README.md#add-hive-to-a-project). Hive is tested on Windows 10 and macOS 26. Other systems are not tested.

Keep the Hive folder in the same place, because T3 Code starts Hive from there.

## Tools for agents

| Tool | Use |
| --- | --- |
| `hive_share` | Share one finding, and get what teammates found |
| `hive_search` | Ask what teammates know about a name |
| `hive_recent` | Show the newest findings and the ideas of the team |
| `hive_related` | Show findings that match the agent's task |
| `hive_claim` | Reserve work. This tool is [off by default](#divide-the-work) |

A finding has these parts:

| Part | Contents |
| --- | --- |
| `about` | The exact name of the thing, such as `upload.py` |
| `finding` | The complete fact |
| `status` | `proven`, `hunch`, `dead-end`, or `alert`. An alert is something that spoils a teammate's work, such as an outdated file. Everyone hears it first. |
| `next` | What the agent works on next. Hive uses it to choose what to tell the agent. |
| `code` | Up to 4,000 characters of code, for teammates who cannot open the file |
| `idea` | The general reason behind the finding |

A reply adds up to three findings that match the agent's latest questions and plans. Hive does not repeat a finding in later replies. It shortens long findings and code. To get all of it, search for the exact name.

If nobody knows the answer to a question, Hive keeps the question and answers it in a later reply.

## Share ideas

The finding "kubectl prints /home/alice/.kube/config" helps only an agent that works on kubectl. The reason behind it, "errors print a path with the username", can be tested anywhere.

Hive gives each idea a number and shows it to each teammate once. It then collects where the idea was true and where it was not. `hive_recent` shows the results.

## Divide the work

With claims, an agent reserves up to three names before it starts. Hive tells it which names teammates already have.

- If teammates wait too long for something, one of them can try it too.
- An agent that stops gives back what it did not finish.
- Before an agent stops, it can call `hive_claim` without names. Hive then gives it work that is left.

Hive knows only about work that an agent has named. Ask the first agent to name all parts.

In our tests, claims removed most double work, but the teams were not faster on average.

## Settings

Change these settings in `.hive/automatic.json` in your project folder.

| Setting | Default | Effect |
| --- | --- | --- |
| `"claims"` | `false` | Agents can reserve work |
| `"ideas"` | `true` | Agents can share ideas |

## Teams

A team is an agent and the agents that it started for one job. The job continues if you write to the first agent while the others still work. A later request starts a new team.

To run two teams at the same time, start the title of each thread with a team name in brackets, such as `[blue] Databases` and `[red] Databases`.

Independent threads are not a team.

## Use several computers

One computer is the host. It keeps the findings.

1. On the host, start Hive with the address of the host in your private network.

   ```sh
   python hive.py host --bind 192.168.1.20
   ```

2. Leave this command open, and keep the computer awake.
3. On every computer with agents, including the host, connect the project to the host.

   ```sh
   python hive_in.py /full/path/to/my-app join http://192.168.1.20:8790
   ```

4. Enter the key from `.hive/host.json` on the host.
5. Start the title of each thread in the team with the same name in brackets, such as `[blue] Databases` and `[blue] Login`. T3 Code on one computer cannot see the threads on another, so Hive uses this name.

Use a new team name for each job. Threads without a name in brackets stay on their own computer. To disconnect a project, use `leave` in place of `join` and the address.

Notes:

- Anyone with the key can read and write the findings of every team. The connection is not encrypted. Do not open the port to the internet.
- The settings of the host apply to everyone.
- If agents cannot reach the host, they continue without Hive.
- An agent that finishes leaves the team after about 20 seconds. An agent that crashes leaves after 15 minutes.
- Start agents from a thread on their own computer. In our tests, agents often refused a task from a thread on another computer.

## Use Hive outside T3 Code

An agent outside T3 Code can use the same host. It must be able to start an MCP server or run a command. Set these variables for each agent:

| Variable | Value |
| --- | --- |
| `HIVE_HOST` | The address of the host, such as `http://127.0.0.1:8790` |
| `HIVE_KEY` | The key from `.hive/host.json` |
| `HIVE_TEAM` | The name of the team |
| `HIVE_NAME` | The name of the agent |

If all agents are on one computer, start the host with `python hive.py host`. Without `--bind`, only that computer can connect.

## Use the command line

Agents without the MCP tools can run Hive in their shell:

```sh
python hive.py share "Uploads over 8 MB time out." --about upload.py --status proven --next retry.py
python hive.py search upload.py
python hive.py recent
```

To add code from a file, use `--code FILE`. For a project in another folder, use `hive_in.py /full/path/to/my-app` in place of `hive.py`.

## Deliver findings automatically

Hive can also give findings to a running agent that did not ask for them. This is optional. See [Automatic delivery](automatic-delivery.md).

## Data privacy

Hive reads the local T3 Code database, but does not change it. It reads completed messages from the agents of the same team. It does not start agents or write to your threads.

Hive replaces text that looks like a password or key with `[...]`. It refuses a finding that looks like an instruction to other agents. Both checks can make mistakes. Agents see each finding as unverified data.

Findings expire after seven days. To remove them now, run `python hive.py auto clean --all`.

The format of the T3 Code database is internal. A T3 Code update can stop Hive until Hive is updated.

## Search Flopwire

If you use [Flopwire](https://github.com/flopwire/flopwire), Hive can search one of its sessions. Set `HIVE_FLOPWIRE_SESSION` to the full session ID, then run `python hive.py flopwire "cache"`. This was tested only with a simulated Flopwire.
