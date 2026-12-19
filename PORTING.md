# Porting pstack to Claude Code, Codex, Grok, and Antigravity

The skills are [pstack](https://github.com/cursor/plugins/tree/main/pstack) verbatim, except where a passage needs Cursor. Commit `22880ab` imports upstream unchanged, so `git diff 22880ab -- skills agents` is the full list of porting edits. Commit `c411450` re-imports the skills that changed up to cursor/plugins@d457567, without the skills upstream added, so diff those skills against `c411450` instead. Commit `39ae9f0` imports the formal verification skills and the `setup-pstack` and `poteto-help` changes that point at them, from the same upstream commit, so diff those files against `39ae9f0`. Commit `e866788` imports every skill and agent file that changed up to cursor/plugins@bf0c7cd, with the `statechart` and `ketchup-video` skills upstream added, so diff those files against `e866788`. Commit `36b337b` imports every skill and agent file that changed up to cursor/plugins@b7b93c3, with the `reframe` skill and the workflow's `worker.md`, and deletes the Orchestrate playbook, so diff those files against `36b337b`. Commit `10f6faa` imports the Eval playbook, `poteto-help` and its recipes, and `statechart` with its Lean 4 mode up to cursor/plugins@8b41f68, with the `no-prose` skill, so diff those files against `10f6faa`. Re-sync the same way: import upstream verbatim in one commit, then reapply these rules in the next.

## Rule

Keep every sentence that works in a terminal CLI. Change a passage only when it names a Cursor tool, path, product, model slug, or UI. Make the smallest edit that works in Claude Code, Codex, Grok, and Antigravity. Do not condense, soften, or restyle anything else. Keep upstream's voice: short declarative sentences, no long dashes, no mid-sentence colons.

## Substitutions

| Upstream (Cursor) | Port |
| --- | --- |
| `Task` tool, `Task` call, Task spawn | subagent, spawn a subagent. `aw-run` in Claude Code and Antigravity, and in Codex or Grok the native tool for that CLI's models and `aw-run` for another provider, per the Subagents section of **workflow** |
| `run_in_background: true` | in the background |
| `subagent_type: generalPurpose` | a general-purpose subagent |
| `subagent_type: "poteto-agent"` | the `delegate` agent |
| readonly subagent | read-only subagent (`aw-run --read-only`, or a native read-only agent) |
| `environment: "cloud"`, cloud workers, `cloud_base_branch` | a local git worktree per worker, created from the named branch |
| Model slugs (`grok-*`, `claude-opus-*`, `composer-*`) and model families | the role's model from `aw-run --resolve <role>`. Families are the providers `claude`, `codex`, `grok`, and `antigravity` |
| `~/.cursor/rules/pstack-models.mdc` and its role lines (`arena runners`) | `~/.config/agent-workflows/models.toml` and its roles (`arena_runners`) |
| "the Task tool rejects a slug" | the spawn or `aw-run` rejects the model |
| `AskQuestion` | ask the user, with the CLI's structured question tool when it has one |
| `create-skill` (Cursor built-in) | the CLI's `skill-creator` skill |
| Cursor transcripts, `~/.cursor/projects/<slug>/agent-transcripts` | Claude Code `~/.claude/projects/<slug>/*.jsonl`, Codex `~/.codex/sessions/YYYY/MM/DD/*.jsonl`, Grok `~/.grok/sessions/<encoded-cwd>/<session-id>/chat_history.jsonl`, Antigravity `~/.gemini/antigravity-cli/brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl` |
| `~/.cursor/skills/`, `.cursor/skills/` | `~/.claude/skills/`, `~/.codex/skills/`, `~/.grok/skills/`, or `~/.gemini/config/skills/`; project `.claude/skills/`, `.agents/skills/`, or `.grok/skills/` |
| Cursor restart, cloud-agent URL | CLI restart; a session id resumed with `claude --resume`, `codex resume`, `grok --resume`, or `agy --conversation` |
| Bugbot | review bots (Bugbot, Codex review, Claude review, and the like) |
| `/loop` | `/loop` in Claude Code and Grok. Codex has no `/loop`, so re-run the check each turn |
| fast slugs, fast mode | the CLI's fast speed tier. A role entry marks it as `model:effort:fast`, which `aw-run` applies to Codex models |
| `/skill-name` invocation | unchanged in Claude Code, Grok, and Antigravity. Codex invokes the same skill as `$skill-name` |
| `icon`, `color`, `is_background` frontmatter | removed. Skill `name` is the kebab-case directory name |

Skills and plugins from other Cursor packages (`cursor-team-kit`'s `deslop`, `control-cli`, `control-ui`; Origin) stay named, marked as optional when installed. MCP references stay. All four CLIs support MCP.

## Renamed

The workflow is manual by default, as upstream's `poteto-mode` is, and `aw skills always workflow` loads it into every session. `poteto-mode` is `workflow`, `poteto-agent` is `delegate`, and `poteto-help` is `pstack-help`. Passages that told the user to start a task with `/poteto-mode` now name `/workflow`, or the always-on setting. Upstream text otherwise keeps its wording.

## Added

- `obsidian-markdown`, `obsidian-bases`, `json-canvas`, and `obsidian-cli`, manual skills copied unchanged from kepano/obsidian-skills@3ccff53. They are not pstack, so `git diff 22880ab -- skills` also shows them as added. Update them by copying the newer upstream folders over these.
- `limits`, `upstream`, and `delegate`, manual skills with no upstream counterpart. `delegate` hands a whole task to the `delegate` role's model, Codex by default, through `aw-run --lead`, and the session checks the diff. `upstream` reports what changed in pstack since the last `Import upstream pstack verbatim` commit.
- `create-formal-verification-skill` names the project skill folder of each CLI, as `create-verification-skill` does. Upstream says only "project-local".
- The `comment_sicko` role, so `no-comments` runs Comment Sicko on a set model. Upstream spawns it on the parent's model. `aw-run --agent` starts the child as an installed agent other than `delegate`.
- With the workflow always on, `aw install` turns off Claude Code's Agent tool, and the workflow runs every Claude Code subagent through `aw-run`. A Claude lead that skipped `aw-run --resolve`, or picked a built-in agent type, spawned subagents on Claude, so Codex roles ran there. Upstream needs no gate, because Cursor's Task tool takes any model.
- The approved check, a workflow trigger with `references/approved-check.md` and a line in **principle-never-block-on-the-human**, and the `aw-gate` hook that `aw install` adds to each CLI. A lead described a locked design from memory in its brief, swapped part of it for code reuse, reviewed the build against that brief, and shipped a PR whose renders did not match the mockup on the same page. Upstream has no such check.
- The source lookup, a workflow trigger and the `aw-check` hook with its `source_check` role, which points the agent at a new message's written sources before it starts. A lead had just published an approved design page, then edited a test widget whose placeholder it kept, and showed the render as the design. Asked about it, it answered "we did account for it" from memory without opening the page, and was wrong in two places. Upstream has no such check.
- Pool roles, `{ pool = [...] }` in `models.toml`. Each spawn takes the next entry in turn, so a role such as `judgment_prose` can split its helpers between Codex and Claude. Upstream roles are one model or a panel.
- `delegate`, and the workflow's Playbooks section, say a delegate does its task itself, and that playbooks and subagent spawns are the lead's. Upstream relies on Cursor subagents being unable to act as leads. Here a native subagent or an `aw-run` child read the always-on workflow and ran playbooks.
- `how` runs its one explainer on the `judgment_prose` role, because every Claude Code spawn here needs a role. Upstream runs it on the parent's model.
- `worker.md` says the sources a kickoff or the `aw-check` hook names are part of the bar, so a worker's "add no check above the bar" never skips the source lookup.
- The `hardest_tasks` role stands where upstream's Fable 5.2 exception stands, with the same rule for when it runs. Upstream's Opus, Fable, and Gemini defaults are not taken, and `aw-run` caps effort at `xhigh` as upstream does.
- Opt-in standing teammates, `aw-run --teammate`, attached as children inside the lead's Herdr tab, and the workflow's Subagents section, the Feature and Autopilot-full playbooks, and `delegate`, which document one-shot attached children as the default and `--teammate` for standing sessions. Upstream gives every fix round and follow-up to a fresh subagent. Here a lead's brief named inputs it had never run, its one-shot delegate could only stop and report, and each of three mistakes cost a full run. A teammate asks and carries on in the same session, and ends automatically when dismissed or when the lead closes. Review, verification, and panels always run fresh.
- The run-your-inputs trigger in the workflow. A lead wrote hand-made inputs into a brief without running them, and its delegate stopped three times, once per broken input. Each took under a minute to check with a scratch program. Upstream's prototype trigger covers a fork, not an input the lead believes is fine.
- `no-prose` lists the rule and skill folders of each CLI where upstream lists `.cursor/rules` and `.cursor/skills`.

## Removed

- `make-bot-ui`. It builds UI for Grok Bot webhooks.
- `automations/` and `docs/guide/`. They are Cursor automations and the Cursor UI guide.
