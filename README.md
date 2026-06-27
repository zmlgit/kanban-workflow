# kanban-workflow

Task-loop automation plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent).

Automates kanban workflow patterns: auto-verify, auto-unblock, auto-complete parent,
board focus propagation, and notify-subscription inheritance.

## Features

| Feature | Hook | What it does |
|---------|------|-------------|
| **Auto-verify** | `kanban_task_completed` | Creates a `Verify: <title>` sub-task assigned to `tester` when a coder/dba task completes |
| **Auto-unblock children** | `kanban_task_completed` | Unblocks blocked child tasks whose all parents are done |
| **Auto-complete parent** | `kanban_task_completed` | Marks a parent task done when all its children are complete |
| **Board focus** | `pre_tool_call` | Latches the `board` argument from any `kanban_*` tool call, persists across the session |
| **Subagent propagation** | `subagent_start` | Propagates the parent session's focused board to spawned child agents |
| **Notify inheritance** | `post_tool_call` | When a task is created with parents, copies notify-subscriptions from parent tasks |
| **Workflow actions** | `transform_tool_result` | Appends `workflow_actions` list to `kanban_complete` results for agent observability |

## Installation

```bash
# Clone this repo into your Hermes plugins directory
git clone https://github.com/zmlgit/kanban-workflow ~/.hermes/plugins/kanban-workflow

# Or via pip (future)
pip install kanban-workflow
```

Then enable the plugin:

```bash
hermes plugins enable kanban-workflow
```

## Configuration

In `~/.hermes/config.yaml`:

```yaml
plugins:
  kanban_workflow:
    # Assignees that trigger auto-verify (default: ["coder", "dba"])
    verify_assignees:
      - coder
      - dba
    # Title keywords that skip auto-verify (case-insensitive substring match)
    trivial_keywords:
      - typo
      - trivial
      - rename
      - cosmetic
      - docs
      - comment
```

## How it works

The plugin registers five Hermes lifecycle hooks:

### Task completion cycle

```
task completes (kanban_complete)
  └─ _on_kanban_task_completed
       ├─ _auto_verify — creates "Verify: <title>" for tester (if coder/dba + non-trivial)
       ├─ _auto_unblock_children — unblocks blocked children whose parents are done
       └─ _auto_complete_parent — marks parent done when all children complete
```

When `kanban_complete`'s result passes through `_on_transform_tool_result`, the
`workflow_actions` list is appended to the JSON result so the agent can see what
was auto-triggered.

### Board focus propagation

```
kanban_show(board="prj-a", ...)
  └─ _on_pre_tool_call
       └─ latches "prj-a" into _CURRENT_BOARD_OVERRIDE (ContextVar)

subagent_start(parent_session, child_session)
  └─ _on_subagent_start
       └─ propagates board to child agent's session_boards dict

kanban_show(...)  [child agent, no explicit board]
  └─ _on_pre_tool_call
       └─ inherits board from session_boards
```

### Notify inheritance

```
kanban_create(parents=["p1"])
  └─ _on_post_tool_call
       └─ copies notify-subscriptions from parent tasks to the new child task
```

## Development

```bash
# Install test deps
pip install pytest

# Run tests
pytest tests/ -v
```

## License

MIT
