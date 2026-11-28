# tmux-agent-popup

[![CI](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml/badge.svg)](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml)

Open coding agents (Claude Code, Codex, GitHub Copilot CLI, OpenCode, Pi, or
anything else you configure) in a large centered floating pane over your
tmux window.

Each agent runs in its own tmux session per project directory, or several
side by side if you like. Hide it and the agent keeps working; bring it back
and you're where you left off. The agent is shown as itself, in a real tmux
pane: tmux draws it as fast as the agent writes, with its own cursor,
colours and scrollback.

Inspired by [craftzdog/tmux-claude-hatch](https://github.com/craftzdog/tmux-claude-hatch).

## Requirements

- tmux 3.8 or newer, for floating panes. On older tmux, use release 0.2,
  which shows agents in popups.
- bash (the macOS system bash 3.2 is fine)
- Python 3 (3.9 or newer, standard library only), for the session picker and
  the status line
- A Powerline or Nerd Font for the chevrons in the titles

## Install

With [TPM](https://github.com/tmux-plugins/tpm):

```tmux
set -g @plugin 'baliharko/tmux-agent-popup'
```

Then press `prefix + I` to install it. Later, `prefix + U` updates it to the
latest version (both are TPM's own keys).

Manually:

```sh
git clone https://github.com/baliharko/tmux-agent-popup ~/.tmux/plugins/tmux-agent-popup
```

```tmux
run-shell ~/.tmux/plugins/tmux-agent-popup/agent-popup.tmux
```

## Usage

| Keys       | Action                                           |
| ---------- | ------------------------------------------------ |
| `prefix a` | Show or hide the agent for the current directory |
| `prefix A` | Pick an agent from the menu                      |
| `prefix u` | Pick from all running agents, or start a new one |

The first time you press `prefix a` in a directory, a menu asks which agent
to start. After that, `prefix a` shows that agent, floating over your
window with the keyboard, and hides it again (the agent keeps running).
Whatever floats there, an agent or the picker, `prefix a` closes it.

To run a different agent in the same directory, press `prefix A`. Agents
already running there are marked with `●`. Once several are running,
`prefix a` shows the one you used last. One agent is shown per window:
showing another puts the first one away.

To run the same agent more than once in a directory, say two Claude Codes
on separate tasks, highlight it in the `prefix A` menu and press `n`. Each
session after the first is numbered: it's titled `Claude Code #2`, and the
picker lists it that way. Picking an agent in the menu as usual shows its
session you used last, as `prefix a` does; to get to another, use the
picker (`prefix u`).

Quitting the agent itself closes it and ends its session. `prefix d` on a
shown agent hides it too, rather than detaching your terminal.

In the menu, press an item's number to pick it, or move with `j`/`k` or the
arrow keys and pick with `l`, `→` or `enter`; `n` picks it for a new
session. `h` or `←` goes back to the
menu before (see Local models), or closes the first one, as `q` and `esc`
do. A mouse click picks too.

### Local models

With [ollama](https://ollama.com) installed, the `prefix A` menu ends with
**Local model ›**, for an agent running on a model on your own machine. It
asks which agent, then which of the models you've downloaded (`ollama
list`), the one you used last first, and starts the agent with `ollama
launch <agent> --model <model>`. `l` and `h` (or the arrow keys) go back
and forth between the three menus, and numbers work in each: with the five
built-in agents, `prefix A 6 3 1` starts Copilot on the first model.

An agent on a local model has a session of its own, so it runs next to the
agent's usual one in the same directory. It's titled with the model
(`Copilot · qwen3.5:35b-a3b-coding-nvfp4`), and the picker shows it after
the agent's name. `prefix a` shows it like any other agent; to switch
models, quit the agent and pick another. While one runs, the menus mark it
with `●`, and picking it again shows it without asking for a model. `n`
on it asks for one, and starts another session next to it: on another
model, if you like.

### Session picker

`prefix u` lists every running agent: the plugin's own sessions, and agents
you started yourself in an ordinary pane. With no agent running, it brings
up the agent menu instead, as `prefix A` does.

The picker takes the place of a shown agent: one box, the selected agent's
screen at the top and the list below. An agent shown in the window goes
home while it's open. The preview follows the agent as it works, redrawing
only what changed, as often as 60 times a second; it starts no programs as
you move or as agents write. Opening an agent closes the picker and shows
the agent itself in its place.

```
● waiting  Claude Code  api                  ~/dev/api
● working  Codex        web                  pane 0:2.0  ~/dev/web
● idle     Copilot      dotfiles             pane 0:0.0  ~/dotfiles
```

- **waiting**: the agent needs you. Claude Code reports this itself when it
  asks for permission or asks you a question (read through `claude
  agents`). Other agents are waiting while the bottom of their screen shows
  a prompt that esc cancels ("esc to cancel"), as Copilot's and Codex's
  approvals and questions do. Any agent also shows as waiting if it rang the
  terminal bell since you last looked at it; showing it clears that. Nothing
  else happens: no notification, no sound, just the mark in the list.
- **working**: Claude Code says it's busy, or the bottom of the agent's
  screen offers to interrupt it ("esc to interrupt" or "esc interrupt"), as
  Claude Code, Codex and Copilot do while they work.
- **idle**: neither; typically finished and ready for your next prompt.

The list updates as agents write: tmux tells the picker which ones were
active, once a second, and it reads only those. The plugin's sessions come
first, most recently used at the top, then agents in ordinary panes.

`pane 0:2.0` is the pane (session:window.pane) where an agent you started
yourself is running. The picker finds those by process name: a process
named like one of the agents in `@agent_popup_agents`, or a node, bun, deno
or python script of that name, every three seconds. An agent whose name
differs from its program's isn't found this way.

With `focus-events on` in your tmux config, which lets tmux know when your
terminal is in the background, the picker stops looking for agents and
copying screens while it is. After `@agent_popup_picker_timeout` seconds in
the background (30 minutes by default, `0` for never) it closes.

| Key                  | Action                                                   |
| -------------------- | -------------------------------------------------------- |
| `j` / `k`            | Move down / up                                           |
| `l` / `enter`        | Open the agent, or switch to its pane                    |
| `h` / `q` / `esc`    | Close the picker (as do `prefix a` and `prefix u`)       |
| `g` / `G`            | First / last agent                                       |
| `n`                  | New agent: the agent menu, for the pane you were in      |
| `/`                  | Search                                                   |
| `ctrl-x`             | Stop it: the whole session, or just the agent in a pane  |

`n` swaps the picker for the `prefix A` menu, for the directory of the pane
under the picker. `h` there goes back to the picker.

In search, every key types into the filter, and `enter` opens the
highlighted match. `esc` goes back to moving, keeping the filter, so you can
move through the matches with `j` and `k`; the key hints then start with the
filter.

### Status line

`scripts/status` shows how many agents are waiting, working and idle, as
the picker marks them, for your tmux status line: a light in the picker's
colours and a count for each.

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
seconds. Claude Code status is queried only when a Claude agent is present,
shared with the picker for three seconds, and limited to a two-second wait.
If the lookup times out, the screen and bell determine its state.

### Moving around with an agent shown

A shown agent is a pane of your window, so tmux's keys work as everywhere:
`prefix n` moves to the next window, leaving the agent shown over the one
you left, `prefix c` opens a window in your session, and `prefix [` scrolls
back through the agent's output. Two keys are adjusted:

- `prefix d` on a shown agent hides it, rather than detaching your terminal.
  Set `@agent_popup_dismiss_keys` to change the list.
- `prefix &` (kill the window) first puts the window's agent back in its own
  session, then asks as usual. tmux kills every pane in a window it kills,
  and runs nothing before that, so an agent shown in a window killed any
  other way, from the command prompt or a script, goes with it. Set
  `@agent_popup_guard_keys` to guard other keys of yours.

An agent can be shown in one place at a time: showing it on another
terminal moves it there.

## Options

```tmux
set -g @agent_popup_key        'a'        # show or hide, after prefix
set -g @agent_popup_menu_key   'A'        # agent menu, after prefix
set -g @agent_popup_picker_key 'u'        # session picker, after prefix
set -g @agent_popup_picker_timeout '1800' # close the picker after this many seconds in the background; 0: never
set -g @agent_popup_root_key   ''         # show or hide without prefix, e.g. 'M-a'
set -g @agent_popup_width      '90%'
set -g @agent_popup_height     '90%'
set -g @agent_popup_border     'rounded'  # single, double, heavy, simple (rounded: single for agents)
set -g @agent_popup_border_style 'fg=green' # frame and title colour
set -g @agent_popup_status     'off'      # status bar in the agent's own session
set -g @agent_popup_dismiss_keys 'd'      # keys that hide a shown agent
set -g @agent_popup_guard_keys '&'        # keys that put agents away first

set -g @agent_popup_claude_cmd  'claude'
set -g @agent_popup_codex_cmd   'codex'
set -g @agent_popup_copilot_cmd 'copilot'
set -g @agent_popup_opencode_cmd 'opencode'
set -g @agent_popup_pi_cmd      'pi'

set -g @agent_popup_local_agents 'claude codex copilot opencode pi' # under Local model
set -g @agent_popup_local_cmd    'ollama launch'
```

@agent_popup_root_key` binds the toggle without the prefix. The key is then
taken from every program running in tmux, so pick one you don't use. On macOS,
`M-` keys need your terminal to send Option as Alt.

Commands can include arguments or wrappers:

```tmux
set -g @agent_popup_claude_cmd 'claude --dangerously-skip-permissions'
```

`@agent_popup_local_agents` lists the agents offered under Local model. By
default it's the built-in agents you have in `@agent_popup_agents`, which
`ollama launch` can all start; add others it can launch (e.g. `qwen`) by name.
`@agent_popup_local_cmd` is the start of their command,
followed by the agent and `--model <model>`, and takes wrappers like the
others: `'direnv exec . ollama launch'`.

The frame of shown agents, the picker and the agent menu, title included, is
in your terminal's green. `@agent_popup_border_style` takes any tmux style,
e.g. `fg=#7e9cd8`. Pane frames have no rounded corners, so `rounded` gives
agents and the picker single lines; the menu keeps it. The menu's other
colours follow `menu-style` and `menu-selected-style`: the menus are the
plugin's own, drawn in a popup like tmux's menus, since those can't be given
keys.

## Adding an agent

List it in `@agent_popup_agents`. The menu shows agents in this order:

```tmux
set -g @agent_popup_agents 'claude codex copilot opencode pi gemini'
set -g @agent_popup_gemini_cmd   'gemini'  # defaults to the agent name
set -g @agent_popup_gemini_label 'Gemini'  # menu and title; defaults to the name
```

The same `_cmd` and `_label` options override the built-in agents.

## Notes

- Agents ask the terminal for its colours to fit their screens to it, and
  tmux answers for a pane in a window a terminal shows. So a new agent
  starts already shown, and gets your terminal's colours; a see-through
  terminal shows through it as anywhere else. (`@agent_popup_transparent`
  and the colour probing of earlier versions are no longer needed.)
- Agent sessions are named `agent-<agent>-<directory>-<hash>`, with `-2`,
  `-3` and so on after it for more than one of an agent in a directory,
  and appear in `prefix s` like any other session. If your terminal ends up
  in one (`tmux attach` picks the session used last), `prefix a` takes it to
  your own session used last, or a new one in the agent's directory, and
  shows the agent there.
- Agents are started by the tmux server, so they get the environment tmux was
  started with, not your pane's. For per-project environments, wrap the
  command: `'direnv exec . claude'` or `'mise exec -- claude'`.
- If an agent exits as soon as it starts (a typo in a flag, say), you get a
  message instead of a popup. Run the command in a shell to see its error.
- Keep API keys out of the `_cmd` options: tmux options are readable by
  anything that can talk to your tmux server. Let the agents read keys from
  their usual config or environment.
- A shown agent fits its window again when the window is resized, through a
  `window-resized` hook added next to any of yours. While hidden, an agent
  keeps the size it was shown at, so showing it again doesn't redraw it.
- `destroy-unattached on` destroys agent sessions as soon as they are
  created, so the plugin can't work with it.

## Troubleshooting

### Bright menu backgrounds after a terminal or tmux update

tmux 3.8 introduced theme-based popup and menu colours. If it detects a
light theme while your terminal uses a dark background, the agent menu can
appear too bright. Set explicit styles in your tmux config, e.g. for
Ghostty's Kanagawa Bones theme:

```tmux
set -g popup-style 'fg=default,bg=default'
set -g popup-border-style 'fg=green,bg=default'
set -g menu-style 'fg=default,bg=default'
set -g menu-selected-style 'fg=#ddd8bb,bg=#49473e'
```

## Development

The end-to-end tests start a private tmux server, attach a real client on a
pty and drive it with key presses, using stand-in commands instead of real
agents. They need tmux 3.8 and pyte:

```sh
python3 -m pip install pyte
# Install shellcheck and tmux through your package manager.
tests/check
```

The check command runs shell lint, compiles the Python scripts, and runs the
end-to-end tests. Set `PYTHON=/path/to/python` to use a virtual environment.

### Reviewing and installing changes

Develop and test in a separate checkout or worktree. TPM's installed copy
(usually `~/.config/tmux/plugins/tmux-agent-popup`) is a different repository;
changes in a development checkout do not update it automatically. Record the
installed revision before updating, adopt only the reviewed revision, then
reload the tmux config. Loading this version over an earlier one puts back
the keys the earlier one wrapped for its popups. To roll back, restore the
recorded revision in the installed checkout and reload again.

## License

MIT
