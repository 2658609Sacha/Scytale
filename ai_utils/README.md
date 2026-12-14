# AI resources

Markdown files that give an AI coding agent what it needs to add another data source to this project.

| File | Purpose |
|---|---|
| [commands/add-integration.md](commands/add-integration.md) | The prompt command: builds an integration step by step |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The base classes, the contract of every hook, the output layout |
| [CONVENTIONS.md](CONVENTIONS.md) | Coding, HTTP, reporting and testing rules |
| [examples/jira.md](examples/jira.md) | A completed spec, which reproduces the Jira integration |

## With Claude Code

Claude Code finds project commands in `.claude/commands/`, so copy the command there once, from the project root:

```bash
# Mac / Linux
mkdir -p .claude/commands && cp ai_utils/commands/add-integration.md .claude/commands/

# Windows (PowerShell)
New-Item -ItemType Directory -Force .claude\commands; Copy-Item ai_utils\commands\add-integration.md .claude\commands\
```

Then start Claude Code in the project root and run:

```
/add-integration zendesk
```

The agent reads the API docs, shows you a spec table, and waits for your approval before writing code.

## With other agents

Open the project in your agent and send:

> Follow the instructions in `ai_utils/commands/add-integration.md`, with `$ARGUMENTS` = `zendesk`.

The agent needs to be able to read and edit files, run commands and read web pages. If it can't browse, paste the relevant API documentation into the chat.

## Reproducing the Jira integration

To test the command, work on a copy of the project with Jira removed: delete `integrations/jira/` and `tests/test_jira.py`, and remove the Jira import and entry from `integrations/__init__.py`. Then run `/add-integration jira` and answer the spec step with the contents of `examples/jira.md`.
