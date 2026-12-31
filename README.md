# T3 Hive

[User guide](docs/guide.md) · [Test results](docs/test-results.md) · [Development](docs/development.md)

T3 Hive lets AI agents that work together in [T3 Code](https://t3.codes) use each other's findings while they work. An agent shares what it found with one call. The reply brings what its teammates found.

![Ben shares that uploads over 8 MB time out. Ana shares a finding about parser.py and plans to work on upload.py. The reply gives Ana what Ben found.](docs/hive-demo.gif)

It works with any model that can call a tool. The agents can be on one computer or on several.

## Add Hive to a project

You need Python 3.11 or later and T3 Code. These steps use PowerShell on Windows. For macOS, use the [commands in the user guide](docs/guide.md#install-hive-on-macos).

1. Get Hive and install its one dependency.

   ```powershell
   git clone https://github.com/dante-e/t3-hive.git
   cd t3-hive
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Turn Hive on for your project. Use the full path of the project folder.

   ```powershell
   .\.venv\Scripts\python.exe hive_in.py C:/work/my-app on
   ```

3. In T3 Code, add a project MCP server named `hive`. Use the command and arguments that step 2 shows. You can also ask an agent to do this.
4. Ask an agent to split a task between several agents, and to share what they find with Hive.

To turn Hive off, run the command in step 2 with `off`.

## When it helps

Hive saves time and double work. It does not save cost, because a team uses more tokens than one agent.

Use it if all of these are true:

- An agent can test what it found by itself.
- The agents cannot already see each other's work.
- A solved part helps with the other parts.
- The work is not one long chain in which everyone waits for the same agent.

In one race on two computers, a team with Hive solved 30 of 31 routines in 4.8 minutes. A team without Hive needed 6.3 minutes. The team with Hive never solved the last routine, and the other team did. See the [test results](docs/test-results.md) for this and other tests, including tests in which Hive did not help.

## Agents on several computers

One computer keeps the findings, and the others connect to it. See [Use several computers](docs/guide.md#use-several-computers).

The connection is not encrypted. Use it only in a private network, such as [Tailscale](https://tailscale.com).

## Data privacy

On one computer, Hive works locally and sends nothing over the network. With several computers, it sends findings, questions, and the names of agents and teams to your host. It does not send your files or chats.

Findings stay in the `.hive` folder of the project for up to seven days. Hive tries to remove passwords and keys, but it can miss some. A finding also goes to the AI provider of each agent that reads it.

## License

T3 Hive is licensed under the MIT License. See [LICENSE](LICENSE) for the full text.
