# Agent Workflows

Lauren Tan's [pstack](https://github.com/cursor/plugins/tree/main/pstack) skills for Claude Code, Codex, Grok, and Antigravity, with every subagent role routed to the model and subscription you choose.

## Install

You need Python 3.11 or newer and at least one of Claude Code, Codex, Grok, or Antigravity (`agy`). Some playbook scripts also need `bun` or `node`.

```sh
git clone https://github.com/shreshthkapai/agent-workflows.git ~/agent-workflows
~/agent-workflows/install.py
```

The installer finds each CLI on your `PATH` and installs into all of them. Start a new session afterwards. Type `/workflow` (`$workflow` in Codex) before a task to run it through the workflow's playbooks, or run `aw skills always workflow` once to load the workflow into every session.

The skills call `aw` and `aw-run` from `~/.local/bin`, so add that directory to your `PATH` if the installer says it is missing.

Update:

```sh
cd ~/agent-workflows && git pull && aw install
```

The `nightly` branch carries skills that have not reached `main` yet, such as `/upstream`. Install it the same way from that branch, and the update command above follows it:

```sh
git clone -b nightly https://github.com/shreshthkapai/agent-workflows.git ~/agent-workflows
~/agent-workflows/install.py
```

To switch an existing checkout, run `cd ~/agent-workflows && git switch nightly && aw install`.

Remove everything the installer added. Your model and skill settings stay.

```sh
aw uninstall
```

## What the installer writes

- The skills to `~/.claude/skills`, `~/.codex/skills`, `~/.grok/skills`, or `~/.gemini/config/skills`.
- The `delegate` and `comment-sicko` agents to each CLI's `agents` directory. Antigravity installs them for `aw-run` with `subagent: false`.
- With the workflow always on, a marked block in `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.grok/AGENTS.md`, or `~/.gemini/config/AGENTS.md` that loads it into every session.
- `aw` and `aw-run` in `~/.local/bin`. `aw` links back to the checkout, so keep the checkout.
- For Claude Code with the workflow always on, an `Agent` entry in `permissions.deny` of `~/.claude/settings.json`, which turns off the Agent tool. `aw skills manual workflow` and uninstall remove it, unless you added it yourself.
- For Claude Code, `CLAUDE_CODE_AUTO_BACKGROUND_TIMEOUT_MS` set to `30000` in the `env` of `~/.claude/settings.json`, unless you set it yourself. A shell command that runs past 30 seconds then moves to the background, and the session keeps working until the command reports back. Without it, Claude Code holds the session until the command's time limit, 2 minutes by default and up to 10. Codex and Grok already move long commands to the background. Uninstall removes it, unless you changed it.
- `aw-gate` in `~/.local/bin`, as a hook on shell commands in `~/.claude/settings.json`, `~/.codex/hooks.json`, and `~/.gemini/config/hooks.json`. Grok gets `~/.grok/hooks/agent-workflows.json` when Claude Code is absent. It pauses the first try of `git push`, `gh pr create`, `gh pr merge`, a release, or a publish or deploy command. If the work came from something you approved, such as a design, spec, or plan, the agent then shows it to you next to what it built and gets your OK on every difference. Only then does it retry, and the same command retried within 10 minutes goes through once. It is a reminder at that moment, not a lock, and it does not cover pages an agent publishes, which start private. Uninstall removes it.
- `aw-check` in `~/.local/bin`, as a hook on each new message in the same files, subagents' briefs and background-task notices included. A small model on the `source_check` role (Haiku by default, then Codex Terra) picks the written sources the message rests on, such as files, docs, designs, or logs, from the session's history and the message itself. It does not read them, and short replies or chat get nothing. The agent gets them as "read these first, then carry on". The history comes from the session's saved file, so it still covers files from before a compaction. When a delegate finishes, `aw-run` runs the same check on the brief, the report, and the lead's history, and ends the report with the sources to review the work against. Only files on disk and links the session or message named get through. In tests each check took 2 to 7 seconds on Haiku, billed to the Claude plan. If Haiku gives no answer, the next model in the role's fallback list tries. Any error lets the message through. Uninstall removes it.
- The model registry at `~/.config/agent-workflows/models.toml`, if you don't have one yet. Installing Antigravity adds its model entries to an existing registry and preserves your role assignments.

A rerun replaces only the files `aw` wrote. It stops before it overwrites a skill or agent it did not install, unless you pass `--force`. Other options are `--runtime codex` for one CLI, `--skills a,b` for a subset, and `--dry-run` to print the plan.

Grok also reads Claude Code's files. With both installed, Grok uses its own copies of the skills and agents. With the workflow always on, Grok loads its block from both instruction files.

## Choose models

Each pstack role, such as `bug_fix` or `arena_runners`, runs on the model you assign it. Each model belongs to one CLI, and that CLI's plan pays for the call. Each CLI's own model setting picks the main agent, so the registry does not list it.

```sh
aw models                                        # every role's model, effort, and speed
aw models set bug_fix opus:high                  # one role
aw models set arena_runners opus:high sol:high   # a panel runs one subagent per entry
```

An entry is `model`, `model:effort`, or `model:effort:fast`. Only Codex models have a fast tier. A list is a panel, one subagent per entry. A single-model role may instead be a `{ pool = [...] }` table, which runs one subagent per spawn and hands out its entries in turn, so `["sol", "sol", "opus"]` sends two of every three spawns to Codex. `aw-run` keeps the turn in `~/.local/state/agent-workflows/pool-turns.json`. A panel role stays a list, because its skill launches each seat with `--index`, which a pool rejects. `aw models set` rejects an unknown role, model, or effort and leaves the file unchanged. To add a model, edit `~/.config/agent-workflows/models.toml`. `/setup-pstack` walks you through every role.

```toml
budget = "large"            # effort for entries that name none: large=xhigh, medium=high, small=medium

[models.opus]
provider = "claude"
model = "opus"
fallback = ["sol", "grok"]  # used when Claude is not installed or reports a usage limit

[roles]
judgment_prose = { pool = ["sol:high", "sol:high", "opus:high"] }
arena_runners = ["opus:high", "sol:high"]
```

The shipped roles use Claude Code, Codex, and Grok models. If a model's CLI is missing, `aw-run` uses the first available model in its `fallback` list.

### Choose models by folder

Add a `[folders]` table to your main registry or the registry named by `AW_MODELS`.

```toml
[folders]
"~/Desktop/code/prescient-labs" = "models-prescient.toml"
```

Put a complete registry beside the main file. To keep client work on Codex and Claude, use explicit Codex and Claude models for all its roles, including `source_check` and every fallback. Start the main session for client work in Codex or Claude Code.

The deepest matching folder wins. Symlinks resolve to their targets, and Git worktrees follow the main repository's folder even when checked out elsewhere. `aw-run` uses the run directory when it matches an override and checks the caller's directory otherwise. Source checks also consider the original Claude project directory and paths from the session history, current message, brief, and report. A source check skips the model call when those locations match different registries. An unavailable or invalid override stops the run. `aw models` shows the active file, and `aw models set` edits that file.

A standing teammate in an overridden folder must use a provider listed in that registry and have started with the same main registry.

### Use Antigravity as the main session

Install Antigravity 1.6.1 and sign in with `agy login`. Install the workflow with `aw install --runtime antigravity`. Set `"agentMode": "accept-edits"` and add `"command(*)"` to `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`, then start Neon at high effort with `agy --model gemini-4-neon --effort high --mode accept-edits` (or plain `agy`). `--mode auto` forces Antigravity's terminal sandbox on. That sandbox blocks `~/.config/agent-workflows` and Herdr's `hc` socket.

Use `aw models set` to assign `neon:high` to coding roles, `helium:high` to routine work, and `opus-agy:high` to reviews, judgment, and the hardest tasks. Use `helium:low` for lookups. The registry's `max_effort` caps each model after applying shifts and on fallback. Opus 5.5 on Antigravity supports up to `high`.

## Choose auto or manual skills

The `workflow` skill is manual by default, as upstream pstack's `/poteto-mode` is. Type `/workflow` (`$workflow` in Codex) at the start of a task that needs rigor. To load it into every session instead, so every task follows its playbooks without a command:

```sh
aw skills always workflow      # adds the marked block to each CLI's global instructions
aw skills manual workflow      # removes it again
```

The always-on workflow adds about 5k tokens of instructions to every session and to every subagent it spawns, and it runs the full playbook even for small fixes.

The model loads an auto skill on its own when a task matches the skill's description, and each auto skill adds its one-line description to every session. A manual skill runs only when you invoke it, as `/name` in Claude Code, Grok, and Antigravity or `$name` in Codex, or when a workflow step calls it.

```sh
aw skills                      # every skill and its mode
aw skills auto reflect         # the model may load it on its own
aw skills manual swarm arena   # only when invoked or called by the workflow
aw skills manual all           # every skill except the workflow, as in upstream
aw skills default swarm        # back to the package default (`all` works here too)
```

`aw skills` changes every installed CLI at once and saves your choices in `~/.config/agent-workflows/skills.toml`, so updates keep them. The package defaults are in `config/invocation.toml`.

## Check plan limits

`aw limits`, or `/limits` in a session (`$limits` in Codex), shows how much of each plan you have used and when each window resets. Claude, Codex, and Antigravity report live numbers. Grok shows its allowance only inside the Grok CLI, so `aw limits` points you to Grok's `/usage`.

## Check upstream

`/upstream` (`$upstream` in Codex) summarizes what changed in pstack since this port last imported it. It lists new and removed skills, says what each changed skill gained, lost, or cut, and recommends which changes to pull. It also checks poteto's `plugins` fork. It only reports and never edits the port.

## Obsidian skills

`obsidian-markdown`, `obsidian-bases`, `json-canvas`, and `obsidian-cli` come unchanged from Steph Ango's [obsidian-skills](https://github.com/kepano/obsidian-skills). They write Obsidian notes, Bases, and Canvas files, and drive the Obsidian CLI. They are manual by default. To let the model load them on its own when you work in a vault:

```sh
aw skills auto obsidian-markdown obsidian-bases json-canvas obsidian-cli
```

## How a subagent reaches another provider

A skill looks up a role with `aw-run --resolve <role>`. In Codex or Grok, if the role's model belongs to that CLI, the lead spawns a native subagent with that model and effort. Cross-provider roles run through `aw-run <role> < brief.md`. Antigravity leads use `aw-run` for every role because native subagents cannot select the exact model. The runner starts `claude -p`, `codex exec`, `grok --prompt-file`, or `agy -p` in headless mode and returns the final message.

In Claude Code with the workflow always on, the Agent tool is off, so every subagent starts through `aw-run`, Claude roles included. A lead cannot reach for a built-in agent type that runs on Claude by default, and nothing runs without a role. The deny rule is in the user settings, so it applies to every Claude Code session, `claude-lite` included. Claude Code's built-in Explore and Plan agents are gone too, though plan mode still mentions them.

- `aw-run` tells each child that it is the lead's delegate, so the child does its task and does not start its own playbook. `--agent NAME` runs the child as another installed agent, as `no-comments` does with `comment-sicko`.
- Inside Herdr, each Codex, Claude, or Antigravity child runs as a visible sub-agent of the calling terminal, and closes when its turn ends. Closing its tab stops it without a fallback. `aw-run` starts these children with Codex's update check, rate-limit model nudge, and access warnings off, and Claude's feedback survey and auto-mode prompt off. When a child still stops on a question, at startup or mid-job, `aw-run` picks nothing itself. A child that reports blocked, or reports nothing within 60 seconds of starting, counts as asking. It messages the lead that started the child, in the lead's own terminal, marked `[aw-run, not the user]`, with the child's screen and the `hc read` and `hc keys` commands to answer it. The lead owns the child finishing and answers whatever it needs. `aw-run` waits 10 minutes for an answer, then runs a child that never started headless, or fails a running one. The run's `questions` field in `runs.jsonl` counts the questions. A read-only Claude child there runs in `dontAsk` mode, because plan mode would wait for approval. Set `AW_HERDR=0` to turn this off.
- Inside Herdr, a writable call to a code role (`feature_refactoring`, `bug_fix`, `perf_issue`, `hillclimb`, `hardest_tasks`, or `delegate`) is a standing teammate by default, so a lead works with a team and not a queue of one-off jobs. `--fresh` runs a one-shot. Read-only calls, panels, and pools always run fresh.
- `--teammate [NAME]` keeps the child of any role open as a standing teammate, inside Herdr only. The first call starts it in the lead's space, in a tab of its own named after the teammate and its folder, and leaves it running. The teammate is named after the role unless you pass a name. Each later call from the same folder sends its message to that session as the next turn and prints the answer. The teammate is told to end its turn with a question when a brief is wrong, and the lead answers with another call, so a mistake in a brief costs one message and not a whole new run. A busy teammate refuses a new message. Its record is the Herdr labels `aw.team`, `aw.cwd`, `aw.session`, and `aw.provider` on its terminal, and it keeps a task log under `~/.local/state/agent-workflows/team/` that the next teammate in that folder reads. `--dismiss [NAME]` closes it. Outside Herdr `--teammate` fails, and never runs a one-shot in its place.
- `--lead` drops that line and the agent, so the child runs the workflow as a lead. `/delegate` uses it to hand a whole task to the `delegate` role's model, Codex by default, and then checks the diff.
- `--all --out <folder>` runs every seat of a panel role at once on the same brief. Each answer goes to `<folder>/<n>-<model>.md`, one line per seat reports `done` or `failed`, and the command exits once every seat is done, nonzero if any failed. The lead waits on one job instead of polling.
- `--shift -2` lowers effort two steps for routine work, and `--shift 1` raises it one step for the hardest work.
- `--read-only` lets a Claude seat read your home folder and `/tmp` and run read-only shell commands, with every write tool turned off. Codex and Grok run in their read-only sandboxes. Antigravity requires Bubblewrap (`bwrap`) and a fresh session. It mounts the filesystem read-only and keeps `~/.gemini/antigravity-cli` writable for CLI state, with an existing `settings.json` mounted read-only.
- Writable Codex jobs enable network access within the `workspace-write` sandbox, including localhost servers and browser checks.
- Writable Antigravity children use `--mode accept-edits` and turn off the terminal sandbox. They merge `read_file(*)` and `command(*)` into your `permissions` from `~/.gemini/antigravity-cli/settings.json` and preserve your `deny` and `ask` rules. `hc`, `aw`, and `aw-run` then run without sandbox failures. `--read-only` keeps `bwrap` and `--mode auto`.
- No CLI runs with a permission or sandbox bypass flag.
- `aw-run` appends each call to `~/.local/state/agent-workflows/runs.jsonl` with its role, provider, model, effort, duration, and token usage.

## Upstream

`PORTING.md` lists every change from upstream. Commits `22880ab` and `c411450` are upstream verbatim, and `PORTING.md` says which one to diff a skill against to see its porting edits. Upstream's [guide](https://github.com/cursor/plugins/tree/main/pstack/docs/guide) explains the workflows. Its Cursor UI steps do not apply here.
