# tmux-agent-popup

[![CI](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml/badge.svg)](https://github.com/baliharko/tmux-agent-popup/actions/workflows/ci.yml)

Open coding agents (Claude Code, Codex, GitHub Copilot CLI, OpenCode, Pi, or
anything else you configure) in a large centered tmux popup.

Each agent runs in its own tmux session per project directory, or several
side by side if you like. Hide the popup and the agent keeps working; bring
it back and you're where you left off.

Inspired by [craftzdog/tmux-claude-hatch](https://github.com/craftzdog/tmux-claude-hatch).

## Requirements

- tmux 3.4 or newer
- bash (the macOS system bash 3.2 is fine)
- Python 3, optional, to prevent cursor flashes during agent redraws.
  Without it, popups use the direct tmux client as before.
- A Powerline or Nerd Font for the chevrons in the titles
- [fzf](https://github.com/junegunn/fzf), for the session picker only (0.46 or
  newer for its j/k navigation)
- [jq](https://jqlang.org), optional, for Claude Code's own status in the
  picker
- perl, for agents' colours with `@agent_popup_transparent on` (macOS and
  most Linux systems come with it)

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
| `prefix a` | Toggle the agent popup for the current directory |
| `prefix A` | Pick an agent from the menu                      |
| `prefix u` | Pick from all running agents, or start a new one |

The first time you press `prefix a` in a directory, a menu asks which agent
to start. After that, `prefix a` toggles that agent's popup: press it inside
the popup to hide it (the agent keeps running), and again to bring it back.

To run a different agent in the same directory, press `prefix A`. Agents
already running there are marked with `●`. Once several are running,
`prefix a` reopens the one you used last.

To run the same agent more than once in a directory, say two Claude Codes
on separate tasks, highlight it in the `prefix A` menu and press `n`. Each
session after the first is numbered: its popup is titled `Claude Code #2`,
and the picker lists it that way. Picking an agent in the menu as usual
reopens its session you used last, as `prefix a` does; to get to another,
use the picker (`prefix u`).

Quitting the agent itself closes the popup and ends its session. `prefix d`
also hides the popup.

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
agent's usual one in the same directory. Its popup is titled with the model
(`Copilot · qwen3.5:35b-a3b-coding-nvfp4`), and the picker shows it after
the agent's name. `prefix a` reopens it like any other agent; to switch
models, quit the agent and pick another. While one runs, the menus mark it
with `●`, and picking it again reopens it without asking for a model. `n`
on it asks for one, and starts another session next to it: on another
model, if you like.

### Session picker

`prefix u` lists every running agent with a live preview of its screen: the
plugin's own sessions, and agents you started yourself in an ordinary pane.
Pressed inside an agent popup, it swaps the popup for the picker. With no
agent running, it brings up the agent menu instead, as `prefix A` does.
The preview follows changing output up to ten times a second. When the screen
stays unchanged, it checks once a second and redraws only on a change. A single
preview worker stays running between frames. The list updates every second while agents are working. An unchanged idle
list backs off to once every three seconds (configurable with
`@agent_popup_picker_interval`, 1–60 seconds; 1 disables backoff). A change
resets the cadence; returning to a focused terminal refreshes immediately.
This can delay a newly changed idle status by up to three seconds by default,
but never slows the live preview. Discovery of agents in ordinary panes reuses a
process snapshot for up to three seconds. The preview shows the agent as its
popup does, colours included, and as wide. On fzf versions without a
timer, previews update once a second instead.

With `focus-events on` in your tmux config, which lets tmux know when your
terminal is in the background, the picker stops updating while it is, and
picks up again within a second of your coming back. Its updates start a
few dozen small programs a second, which adds up, more so with an endpoint
scanner (Microsoft Defender, CrowdStrike) inspecting every one. After
`@agent_popup_picker_timeout` seconds in the background (30 minutes by
default, `0` for never) it closes, so a picker left open doesn't sit there
for hours. On fzf without a timer it only stops updating.

```
● waiting  Claude Code  api                  open         ~/dev/api
● working  Codex        web                  pane 0:2.0   ~/dev/web
● idle     Copilot      dotfiles             pane 0:0.0   ~/dotfiles
```

- **waiting**: the agent needs you. Claude Code reports this itself when it
  asks for permission or asks you a question (read through `claude agents`,
  which needs jq). Other agents are waiting while the bottom of their screen
  shows a prompt that esc cancels ("esc to cancel"), as Copilot's and
  Codex's approvals and questions do. Any agent also shows as waiting if it
  rang the terminal bell since you last looked at it; opening it clears
  that. Nothing else happens: no notification, no sound, just the mark in
  the list.
- **working**: Claude Code says it's busy, or the bottom of the agent's
  screen offers to interrupt it ("esc to interrupt" or "esc interrupt"), as
  Claude Code, Codex and Copilot do while they work.
- **idle**: neither; typically finished and ready for your next prompt.

The plugin's sessions come first, most recently opened at the top, then
agents in ordinary panes. The order doesn't change as agents start
and stop working, so rows don't move under the cursor.

`open` marks a session shown in a popup right now. `pane 0:2.0` is the pane
(session:window.pane) where an agent you started yourself is running. The
picker finds those by process name: a process named like one of the agents in
`@agent_popup_agents`, or a node, bun, deno or python script of that name.
An agent whose name differs from its program's isn't found this way.

The picker opens in **nav** mode, which shows just the agents and the keys:

| Key                  | Action                                                   |
| -------------------- | -------------------------------------------------------- |
| `j` / `k`            | Move down / up                                           |
| `l` / `enter`        | Open the agent: in its popup, or switch to its pane      |
| `h` / `q` / `esc`    | Close the picker                                         |
| `g` / `G`            | First / last agent                                       |
| `n`                  | New agent: the agent menu, for the pane you were in      |
| `/`                  | Search                                                   |
| `ctrl-x`             | Kill it: the whole session, or just the agent in a pane  |

`n` swaps the picker for the `prefix A` menu, for the directory of the pane
under the picker (under the agent popup, if you opened the picker from one).
`h` there goes back to the picker.

In **search** mode an input line comes up: every key types into the filter,
and `enter` opens the highlighted match. `esc` hides the input line and goes
back to nav mode, keeping the filter, so you can move through the matches with
`j` and `k`; the key hints then start with the filter.

Nav and search mode need fzf 0.46 or newer, and hiding the input line in nav
mode 0.59. On fzf 0.46 to 0.58 the input line always shows, and any other
letter also starts a search. With older fzf the picker is a plain fzf list:
type to filter, arrows to move, `enter` to open, `ctrl-x` to kill, `esc` to
close, and from fzf 0.38 `ctrl-n` for a new agent.

A session opens in a popup of its own, titled with the agent's name, in
place of the picker's.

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

### Moving around with the popup open

Window and pane keys pressed inside the popup act on the window under it:
`prefix n` closes the popup and moves to the next window, `prefix 3` to
window 3, and `prefix c` opens a new window there rather than in the agent's
session. Whatever these keys are bound to in your config still applies, so
a `new-window -c "#{pane_current_path}"` starts in the directory of the pane
under the popup. The keys are `0`–`9` and `c n p l w s ( ) h j k` by
default; set `@agent_popup_passthrough_keys` to change the list. Other keys
keep working inside the popup, e.g. `prefix [` to scroll back through the
agent's output.

## Options

```tmux
set -g @agent_popup_key        'a'        # toggle, after prefix
set -g @agent_popup_menu_key   'A'        # agent menu, after prefix
set -g @agent_popup_picker_key 'u'        # session picker, after prefix
set -g @agent_popup_picker_interval '3'   # maximum idle list refresh interval; 1 keeps one-second updates
set -g @agent_popup_picker_timeout '1800' # close the picker after this many seconds in the background; 0: never
set -g @agent_popup_root_key   ''         # toggle without prefix, e.g. 'M-a'
set -g @agent_popup_width      '90%'
set -g @agent_popup_height     '90%'
set -g @agent_popup_border     'rounded'  # any popup-border-lines value
set -g @agent_popup_border_style 'fg=green' # frame and title colour
set -g @agent_popup_status     'off'      # status bar inside the popup
set -g @agent_popup_transparent 'off'     # 'on' for a see-through terminal
set -g @agent_popup_passthrough_keys '0 1 2 3 4 5 6 7 8 9 c n p l w s ( ) h j k'

set -g @agent_popup_claude_cmd  'claude'
set -g @agent_popup_codex_cmd   'codex'
set -g @agent_popup_copilot_cmd 'copilot'
set -g @agent_popup_opencode_cmd 'opencode'
set -g @agent_popup_pi_cmd      'pi'

set -g @agent_popup_local_agents 'claude codex copilot opencode pi' # under Local model
set -g @agent_popup_local_cmd    'ollama launch'
```

`@agent_popup_root_key` binds the toggle without the prefix. The key is then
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

`@agent_popup_transparent` is for a terminal with a see-through background.
Agent panes are filled with your terminal's background colour, so that agents
asking for it get an answer (see Notes), and the terminal draws a filled
background solid. With `on` the background is left to the terminal, and shows
through as elsewhere. tmux can't answer for a background it doesn't draw, so
the plugin answers agents asking for it with your terminal's, and they look
as they do in an ordinary pane. That needs perl; without it they get no
answer and use their own defaults: Copilot falls back to plain colours, and
Codex leaves its prompt unshaded.

The frame of the popups and the agent menu, title included, is in your
terminal's green. `@agent_popup_border_style` takes any tmux style, e.g.
`fg=#7e9cd8`, or `default` to follow tmux's own `popup-border-style` and
`menu-border-style`. The menu's other colours follow `menu-style` and
`menu-selected-style`: the menus are the plugin's own, drawn in a popup
like tmux's menus, since those can't be given keys.

## Adding an agent

List it in `@agent_popup_agents`. The menu shows agents in this order:

```tmux
set -g @agent_popup_agents 'claude codex copilot opencode pi gemini'
set -g @agent_popup_gemini_cmd   'gemini'  # defaults to the agent name
set -g @agent_popup_gemini_label 'Gemini'  # menu and title; defaults to the name
```

The same `_cmd` and `_label` options override the built-in agents.

## Notes

- Agents ask the terminal for its colours, and some (Copilot) for its
  palette, to fit their screens to it; in a popup the terminal can't answer.
  So the plugin learns your terminal's colours and palette once, with a
  short-lived background window whose status-line entry is blank, and gives
  them to each new agent's pane; agents then look the same as in an ordinary
  pane. The palette needs tmux 3.6 or newer, which is also when tmux started
  passing palette questions on in ordinary panes. Both need a terminal tmux
  draws RGB colours on (the `RGB` terminal feature). Reloading the config
  learns them again, e.g. after changing your terminal's theme. Agents
  already running keep the colours they started with.
- Agent sessions are named `agent-<agent>-<directory>-<hash>`, with `-2`,
  `-3` and so on after it for more than one of an agent in a directory,
  and appear in `prefix s` like any other session. If you switch to one there, `prefix a`
  won't detach your terminal; switch back with `prefix s` or `prefix (`.
- Agents are started by the tmux server, so they get the environment tmux was
  started with, not your pane's. For per-project environments, wrap the
  command: `'direnv exec . claude'` or `'mise exec -- claude'`.
- If an agent exits as soon as it starts (a typo in a flag, say), you get a
  message instead of a popup. Run the command in a shell to see its error.
- Keep API keys out of the `_cmd` options: tmux options are readable by
  anything that can talk to your tmux server. Let the agents read keys from
  their usual config or environment.
- tmux keeps a popup at the size it opened with, only shrinking it to fit a
  smaller terminal. So when a terminal is resized, the plugin opens its
  popup there again at the new size, through a `client-resized` hook added
  next to any of yours. The agent keeps running; the picker starts afresh.
- `destroy-unattached on` destroys agent sessions as soon as they are
  created, so the plugin can't work with it.

## Troubleshooting

### Cursor flashes while an agent is drawing

tmux draws a popup's output as it arrives, with the cursor showing, and
ignores synchronized output inside popups, including in tmux 3.8. With
Python 3 available, the plugin passes each burst of the agent's output on so
that tmux draws it as one synchronized update, which your terminal shows all
at once (Ghostty, kitty, WezTerm, iTerm2 and others support this). For that,
the agent gets one column less than the inside of the popup. Close and
reopen an existing popup after updating to use the fix; the agent keeps
running.

### Bright popup backgrounds after a terminal or tmux update

tmux 3.8 introduced theme-based popup and menu colours. If it detects a
light theme while your terminal uses a dark background, popups can appear
too bright. The plugin's menu selection renderer also does not yet resolve
tmux's new colour names such as `themeyellow`.

Set explicit styles in your tmux config to use the terminal's default
background and readable menu selection colours. This example matches
Ghostty's Kanagawa Bones theme:

```tmux
set -g popup-style 'fg=default,bg=default'
set -g popup-border-style 'fg=green,bg=default'
set -g menu-style 'fg=default,bg=default'
set -g menu-selected-style 'fg=#ddd8bb,bg=#49473e'
```

Choose selection colours to suit your theme, reload your tmux config, and
close and reopen the popup. These settings apply to tmux's other popups and
menus too. Keep `@agent_popup_transparent on` if you want agent panes to
retain your terminal's transparency.

## Development

The end-to-end tests start a private tmux server, attach a real client on a
pty and drive it with key presses, using stand-in commands instead of real
agents. They need pyte, and fzf for the picker tests (skipped without it):

```sh
python3 -m pip install pyte
# Install shellcheck, tmux, and fzf through your package manager.
tests/check
```

The check command includes shell lint, performance, attachment lifecycle,
end-to-end, and cursor tests. Set `PYTHON=/path/to/python` to use a virtual
environment. Lifecycle checks use real PTYs and private servers; they verify
that closing a popup removes its routing metadata and detach hook without
stopping the agent or disturbing another client.

### Reviewing and installing changes

Develop and test in a separate checkout or worktree. TPM's installed copy
(usually `~/.config/tmux/plugins/tmux-agent-popup`) is a different repository;
changes in a development checkout do not update it automatically. Record the
installed revision before updating, adopt only the reviewed revision, then
reload the tmux config and close/reopen existing popups. To roll back, restore
the recorded revision in the installed checkout and reload/reopen again.
Existing popups opened before the cleanup change gain detach cleanup when
reopened with the updated plugin.

## License

MIT
