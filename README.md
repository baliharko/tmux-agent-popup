# tmux-agent-popup

[![CI](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml/badge.svg)](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml)

Coding agents one key away in tmux: Claude Code, Codex, GitHub Copilot CLI,
OpenCode, Pi, or anything else you configure.

`prefix a` brings up the agent for the directory you're in, in a large
floating pane over your window. Press it again and the agent goes away but
keeps running in its own tmux session, one per project; bring it back and
you're where you left off. `prefix u` shows every agent you have running,
with a live preview of each, and what it's doing: working, idle, or waiting
for you.

Agents are shown as real tmux panes, so they draw as fast as they write,
with their own cursor, colours and scrollback.

Inspired by [craftzdog/tmux-claude-hatch](https://github.com/craftzdog/tmux-claude-hatch).

## Requirements

- tmux 3.8 or newer (for floating panes)
- bash (the macOS system bash 3.2 is fine)
- Python 3.9 or newer, standard library only
- A Powerline or Nerd Font, for the chevrons in the titles

## Install

With [TPM](https://github.com/tmux-plugins/tpm):

```tmux
set -g @plugin 'baliharko/tmux-agent-popup'
```

Then press `prefix I` to install it. `prefix U` updates it later (both are
TPM's own keys).

Manually:

```sh
git clone https://github.com/baliharko/tmux-agent-popup ~/.tmux/plugins/tmux-agent-popup
```

```tmux
run-shell ~/.tmux/plugins/tmux-agent-popup/agent-popup.tmux
```

## Usage

| Keys       | Action                                              |
| ---------- | --------------------------------------------------- |
| `prefix a` | Show or hide the agent for the current directory    |
| `prefix A` | The agent menu: start or show an agent here         |
| `prefix u` | The picker: every running agent, with a preview     |

The first time you press `prefix a` in a directory, the menu asks which
agent to start. After that, `prefix a` shows that agent with the keyboard,
and hides it again. Whatever floats over the window, an agent or the
picker, `prefix a` closes it.

To run a different agent in the same directory, press `prefix A`. Agents
already running there are marked with `●`. With several running, `prefix a`
shows the one you used last. One agent is shown in a window at a time:
showing another puts the first one away.

To run the same agent more than once in a directory, say two Claude Codes on
separate tasks, highlight it in the menu and press `n`. Each session after
the first is numbered, `Claude Code #2`. Picking an agent in the menu shows
its session you used last, as `prefix a` does; to get to another, use the
picker.

Quitting the agent ends its session. `prefix d` on a shown agent hides it
rather than detaching your terminal.

### The agent menu

Press an item's number to pick it, or move with `j`/`k` or the arrow keys
and pick with `l`, `→` or `enter`; `n` picks it for a new session. `h` or
`←` goes back to the menu before, or closes the first one, as `q` and `esc`
do. A mouse click picks too.

### Local models

With [ollama](https://ollama.com) installed, the menu ends with
**Local model ›**, for an agent running on a model on your own machine. It
asks which agent, then which of the models you've downloaded (`ollama
list`), the one you used last first, and starts the agent with `ollama
launch <agent> --model <model>`. Numbers work in each menu: with the five
built-in agents, `prefix A 6 3 1` starts Copilot on the first model.

An agent on a local model has a session of its own, next to the agent's
usual one in the same directory, and is titled with the model
(`Copilot · qwen3.5:35b-a3b-coding-nvfp4`). `prefix a` shows it like any
other agent; to switch models, quit it and pick another. Picking it again in
the menu shows it without asking for a model; `n` on it starts another
session, on another model if you like.

### The picker

`prefix u` opens the picker where agents are shown: the selected agent's
screen at the top, and the list of every running agent below. The preview
follows the agent as it works. With no agent running, `prefix u` brings up
the menu instead.

```
● waiting  Claude Code  api                  ~/dev/api
● working  Codex        web                  pane 0:2.0  ~/dev/web
● idle     Copilot      dotfiles             pane 0:0.0  ~/dotfiles
```

| Key                  | Action                                                    |
| -------------------- | --------------------------------------------------------- |
| `j` / `k`            | Move down / up                                            |
| `g` / `G`            | First / last agent                                        |
| `l` / `enter`        | Open the agent (or switch to its pane, see below)         |
| `/`                  | Search; `esc` goes back to moving and keeps the filter    |
| `n`                  | The agent menu, for the pane the picker was opened from   |
| `ctrl-x`             | Stop the agent                                            |
| `h` / `q` / `esc`    | Close (as do `prefix a` and `prefix u`)                   |

Opening an agent shows it in the picker's place. `ctrl-x` ends a session's
agent with its whole session, and stops an agent you started yourself in its
pane, leaving the pane. In the menu that `n` brings up, `h` goes back to the
picker.

Each agent is marked with what it's doing:

- **waiting**: it needs you. Claude Code reports this itself when it asks
  for permission or a question (read through `claude agents`). Other agents
  are waiting while the bottom of their screen shows a prompt that esc
  cancels ("esc to cancel"), as Copilot's and Codex's approvals do. Any
  agent is also waiting if it rang the terminal bell since you last looked
  at it.
- **working**: Claude Code says it's busy, or the bottom of the screen
  offers to interrupt ("esc to interrupt"), as Claude Code, Codex and
  Copilot do while they work.
- **idle**: neither; typically done and ready for your next prompt.

The plugin's own sessions come first, the one used last at the top. Agents
you started yourself in an ordinary pane follow, marked with their pane
(`pane 0:2.0`, session:window.pane); opening one switches your terminal to
that pane. The picker finds them by process name: a program named like one
of `@agent_popup_agents`, or a node, bun, deno or python script of that
name.

With `focus-events on` in your tmux config, the picker rests while your
terminal is in the background, and closes after
`@agent_popup_picker_timeout` seconds there (30 minutes by default, `0` for
never).

### Working with a shown agent

A shown agent is a pane of your window, so tmux's keys work as everywhere:
`prefix [` scrolls back through its output, `prefix n` moves to the next
window (the agent stays shown over the window it was in), `prefix c` opens a
window in your session.

`prefix &` first puts the window's agent back in its session, then asks
whether to kill the window as usual. tmux kills every pane in a window it
kills, so an agent shown in a window killed any other way, from the command
prompt or a script, goes with it. Add other keys of yours that kill windows
to `@agent_popup_guard_keys`.

With the stock split bindings, `prefix %` and `prefix "` split a focused
agent or one of its popup panes. A closed split gives its space back to
the surviving pane or branch. Hiding and reopening the agent preserves
its split layout and running processes.

Custom split bindings can call `scripts/popup-layout split` with the
focused pane ID and axis (`h` or `v`) when `@agent_popup_home` or
`@agent_popup_split_owner` is set on that pane. Custom directional bindings
can call `scripts/popup-layout focus` with the pane ID and direction
(`L`, `D`, `U`, or `R`) under the same condition.

An agent is shown in one place at a time: showing it in another terminal
moves it there. If your terminal ends up in an agent's own session, as
`tmux attach` can when that's the session used last, `prefix a` takes you to
your own session, or a new one in the agent's directory, and shows the agent
there.

### Status line

`scripts/status` prints how many agents are waiting, working and idle, as
the picker marks them: a light in the picker's colours and a count for each.

```
● 1  ● 2  ● 1        red: waiting · yellow: working · green: idle
```

States with no agents are left out, and with no agents running it prints
nothing. The lights use your terminal's red, yellow and green; the counts
are in the status line's default colour (`fg=default`). Add it to
`status-right`:

```tmux
set -ag status-right ' #(~/.config/tmux/plugins/tmux-agent-popup/scripts/status)'
```

Or, with a theme built on status-line segments, as a custom one. For
[dracula](https://draculatheme.com/tmux) and themes derived from it:

```tmux
set -g @dracula-plugins "custom:$HOME/.config/tmux/plugins/tmux-agent-popup/scripts/status time"
set -g @dracula-show-empty-plugins false  # hide it while no agent runs
set -g @dracula-custom-plugin-colors "dark_gray white"  # lights on a dark background
```

Use your plugin path. tmux reruns the script every `status-interval`
seconds. It asks Claude Code for its status only when a Claude Code agent
runs, shares the answer with the picker for three seconds, and waits at
most two seconds for it.

## Options

```tmux
set -g @agent_popup_key            'a'        # show or hide, after prefix
set -g @agent_popup_menu_key       'A'        # agent menu, after prefix
set -g @agent_popup_picker_key     'u'        # picker, after prefix
set -g @agent_popup_root_key       ''         # show or hide without prefix, e.g. 'M-a'
set -g @agent_popup_width          '90%'
set -g @agent_popup_height         '90%'
set -g @agent_popup_border         'rounded'  # rounded, single, double, heavy or simple
set -g @agent_popup_border_style   'fg=green' # frame and title colour
set -g @agent_popup_status         'off'      # status bar in the agents' own sessions
set -g @agent_popup_picker_timeout '1800'     # close the picker after this many seconds in the background; 0: never
set -g @agent_popup_dismiss_keys   'd'        # keys that hide a shown agent instead of their usual action
set -g @agent_popup_guard_keys     '&'        # keys that put the window's agent away first

set -g @agent_popup_agents       'claude codex copilot opencode pi'
set -g @agent_popup_claude_cmd   'claude'
set -g @agent_popup_codex_cmd    'codex'
set -g @agent_popup_copilot_cmd  'copilot'
set -g @agent_popup_opencode_cmd 'opencode'
set -g @agent_popup_pi_cmd       'pi'

set -g @agent_popup_local_agents 'claude codex copilot opencode pi' # under Local model
set -g @agent_popup_local_cmd    'ollama launch'
```

`@agent_popup_root_key` binds the toggle without the prefix. The key is then
taken from every program running in tmux, so pick one you don't use. On
macOS, `M-` keys need your terminal to send Option as Alt.

Commands can include arguments or wrappers:

```tmux
set -g @agent_popup_claude_cmd 'claude --dangerously-skip-permissions'
```

`@agent_popup_local_agents` lists the agents offered under Local model: by
default the built-in agents in `@agent_popup_agents`, which `ollama launch`
can all start; add others it can launch (e.g. `qwen`) by name.
`@agent_popup_local_cmd` is the start of their command, followed by the
agent and `--model <model>`, and takes wrappers like the others:
`'direnv exec . ollama launch'`.

Frames are in your terminal's green; `@agent_popup_border_style` takes any
tmux style, e.g. `fg=#7e9cd8`. tmux draws pane frames without rounded
corners, so `rounded` gives agents and the picker single lines, and the
agent menu rounded ones. The menu's other colours follow `menu-style` and
`menu-selected-style`.

## Adding an agent

List it in `@agent_popup_agents`. The menu shows agents in this order:

```tmux
set -g @agent_popup_agents 'claude codex copilot opencode pi gemini'
set -g @agent_popup_gemini_cmd   'gemini'  # defaults to the agent name
set -g @agent_popup_gemini_label 'Gemini'  # menu and title; defaults to the name
```

The same `_cmd` and `_label` options override the built-in agents.

## Notes

- Agent sessions are named `agent-<agent>-<directory>-<hash>`, with `-2`,
  `-3` and so on after it for more than one of an agent in a directory, and
  appear in `prefix s` like any other session.
- Agents are started by the tmux server, so they get the environment tmux
  was started with, not your pane's. For per-project environments, wrap the
  command: `'direnv exec . claude'` or `'mise exec -- claude'`.
- A new agent starts already shown, so tmux can answer its questions about
  your terminal's colours. A see-through terminal shows through agents as
  through any pane.
- If an agent exits as soon as it starts (a typo in a flag, say), you get a
  message instead. Run the command in a shell to see its error.
- Keep API keys out of the `_cmd` options: tmux options are readable by
  anything that can talk to your tmux server. Let the agents read keys from
  their usual config or environment.
- A shown agent and the picker fit the window again when it's resized; a
  hidden agent keeps the size it was shown at.
- While the picker is open, it holds one connection to tmux (a control-mode
  client, read-only) attached to your session: `list-clients` shows it,
  and your `client-attached` and `client-detached` hooks run as it opens
  and closes.
- `destroy-unattached on` destroys agent sessions as soon as they are
  created, so the plugin can't work with it.

## Troubleshooting

### Bright menu colours with tmux 3.8

tmux 3.8 picks popup and menu colours from your terminal's theme. If it
takes a dark terminal for a light one, the agent menu can come out too
bright. Set explicit styles, e.g. for Ghostty's Kanagawa Bones theme:

```tmux
set -g popup-style 'fg=default,bg=default'
set -g popup-border-style 'fg=green,bg=default'
set -g menu-style 'fg=default,bg=default'
set -g menu-selected-style 'fg=#ddd8bb,bg=#49473e'
```

## Development

The end-to-end tests start a private tmux server, attach a real client on a
pty and drive it with key presses, using stand-in commands instead of real
agents. They need tmux 3.8, shellcheck and pyte:

```sh
python3 -m pip install pyte
tests/check
```

`tests/check` runs shellcheck, compiles the Python scripts and runs the
end-to-end tests. Set `PYTHON=/path/to/python` to use a virtual environment.

## License

MIT
