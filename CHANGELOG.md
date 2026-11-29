# Changelog

## Unreleased

- A pane split off a shown agent goes with it: hiding the agent takes the
  pane along, showing it brings both back as they were, and the agent gets
  its full size back when the pane closes (tmux gave that room to no one).
- Fixes from a review of 0.3.0: opening or stopping from the picker an
  agent shown in another window; an agent opened from the picker after a
  resize; the picker closing back to the pane under an agent; frame
  options set on your window instead of the agent's pane; a frame style
  with spaces; `detach-on-destroy` no longer forced on agent sessions.

## 0.3.0

Needs tmux 3.8 and Python 3 (standard library). fzf, jq and perl are no
longer used.

- Agents are shown as tmux 3.8 floating panes instead of popups: the
  agent's own pane floats over your window, drawn by tmux as fast as the
  agent writes, with its own cursor, colours and scrollback. Showing one
  takes about 100 ms. New agents start already shown, so they get your
  terminal's colours. tmux's keys work as in any pane; `prefix d` on a
  shown agent hides it, and `prefix &` puts the window's agent away before
  killing the window. Loading this version over 0.2 puts back the keys 0.2
  wrapped.
- The picker (`prefix u`) is the plugin's own: one box where agents are
  shown, the selected agent's screen above a list of every running agent.
  The preview follows the agent up to 60 times a second, and moving to
  another agent shows it in about 25 ms. The list keeps a third of the
  box. `n` brings up the agent menu, `ctrl-x` stops an agent, even one that
  ignores the hang-up, and `/` searches. With `focus-events on`, the picker
  rests while your terminal is in the background and closes after
  `@agent_popup_picker_timeout` seconds there.
- The picker marks agents as **waiting** when they need you: Claude Code's
  own status, a prompt that esc cancels (Copilot's and Codex's approvals),
  or a terminal bell since you last looked. Copilot's "esc interrupt"
  counts as working.
- `prefix a` closes whatever floats over the window, an agent or the
  picker, and in an agent's own session (where `tmux attach` can land) it
  takes you to your own session and shows the agent there.
- Several sessions of one agent in a directory: `n` in the `prefix A` menu
  starts another, numbered `Claude Code #2`.
- Agents on a local model: with ollama installed, the menu ends with
  **Local model ›**, which asks for the agent and one of your models and
  starts it with `ollama launch`, in a session of its own.
  `@agent_popup_local_agents` and `@agent_popup_local_cmd` configure it.
- Pi and OpenCode are built-in agents.
- The agent menu is the plugin's own: `l`/`→` pick, `h`/`←` go back, and
  keys typed in one go, like `prefix A 6 3 1`, reach each menu in turn. Its
  highlight works with tmux 3.8's theme colours.
- `scripts/status` summarises the agents for the status line: a red,
  yellow and green light (waiting, working, idle) with a count each.
- Frames are in your terminal's green; `@agent_popup_border_style` sets
  another style.
- Agents started by hand in ordinary panes are listed as `pane 0:2.0`.
  Dead panes kept by `remain-on-exit` are no longer listed.

## 0.2.0

- `prefix u` opens a session picker: every running agent in fzf, with a live
  preview of its screen. It includes agents started by hand in ordinary
  panes. The list and preview update every second, and agents showing "esc to
  interrupt" are marked working. `enter` opens one, `ctrl-x` kills it.
- The picker opens in a nav mode: `j`/`k` move, `l` opens, `h`/`q` close,
  `/` or any other key searches (fzf 0.46 or newer).
- Window and pane keys pressed inside an agent popup (`prefix n`, `prefix 3`,
  ...) close it and act on the window underneath, using your own bindings.

## 0.1.0

First release.

- `prefix a` toggles an agent popup for the current directory. The first time,
  a menu asks which agent to start; after that the same key shows and hides
  it, and the agent keeps running while hidden.
- `prefix A` opens the agent menu to start or switch to another agent.
  Agents already running in the directory are marked.
- Optional prefix-less toggle key (`@agent_popup_root_key`).
- Claude Code, Codex and GitHub Copilot CLI out of the box; any other agent
  through `@agent_popup_agents`.
- Configurable commands, labels, popup size, border and status bar.
