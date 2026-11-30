# tmux-agent-popup

Show a coding agent in a floating tmux pane for the current directory.
Hide it and it keeps running. The picker shows running agents with a live
preview and their status.

## Install

Requires tmux 3.8+, Bash, Python 3.9+, and the agent CLI you want to use.

Add this to your tmux config for TPM, reload the config, then press `prefix I`.

```tmux
set -g @plugin 'baliharko/tmux-agent-popup'
```

For a manual install, clone this repo and add
`run-shell /path/to/tmux-agent-popup/agent-popup.tmux` to your tmux config.

## Use

| Key | Action |
| --- | --- |
| `prefix a` | Show or hide the current directory's agent |
| `prefix A` | Choose an agent for this directory |
| `prefix u` | Pick a running agent |

In the agent menu, press `n` to start another session for the selected agent.
In the picker, use `/` to search and Enter to open. With Ollama installed, choose
**Local model** in the agent menu.

## Configure

The default agents are Claude Code, Codex, Copilot CLI, OpenCode, and Pi.
Set the menu order and add or override commands in your tmux config.

```tmux
set -g @agent_popup_agents 'claude codex gemini'
set -g @agent_popup_gemini_cmd 'gemini'
```

The plugin sets `destroy-unattached` off for its own sessions so agents
keep running across detach and reattach.

MIT. Inspired by [tmux-claude-hatch](https://github.com/craftzdog/tmux-claude-hatch).
