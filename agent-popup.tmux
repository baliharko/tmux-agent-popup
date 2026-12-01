#!/usr/bin/env bash
# tmux-agent-popup: show coding agents floating over your tmux window, each
# in its own persistent tmux session per project directory.
#
# TPM runs this file on startup. It only installs key bindings; the behaviour
# lives in scripts/.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/helpers.sh
. "$DIR/scripts/helpers.sh"

# Agents are shown in floating panes, which tmux has from 3.8. #{version}
# is the server's, e.g. "3.8" or "next-3.9".
version="$(tmux display-message -p '#{version}' | sed 's/[^0-9.]//g')"
case "$version" in
[0-9]*.[0-9]*)
  major="${version%%.*}" minor="${version#*.}"
  if [ "$major" -lt 3 ] || { [ "$major" -eq 3 ] && [ "${minor%%.*}" -lt 8 ]; }; then
    tmux display-message "tmux-agent-popup needs tmux 3.8 or newer"
    exit 0
  fi
  ;;
esac

# Bindings and menu items find the scripts through this option and quote it
# with #{q:}, so the install path can contain spaces, quotes or #.
tmux set-option -g @agent_popup_dir "$DIR"


# bind_script <table> <key> <script>
bind_script() {
  tmux bind-key -T "$1" "$2" \
    run-shell -b "#{q:@agent_popup_dir}/scripts/$3 #{q:client_name} #{q:pane_id}"
}

bind_script prefix "$(get_option @agent_popup_key a)" toggle
bind_script prefix "$(get_option @agent_popup_menu_key A)" choose-agent
# The picker starts in its own pane straight from the key: no shell script
# first, as it's the program a key press waits for. Formats can't go into
# the pane's command, so the client and pane go in window options for it.
# The pane starts where the picker (agents.py) keeps it. With no agent
# session running, choose-session decides instead: agents started by hand
# get the picker, otherwise the agent menu comes up; no picker shows first.
# Pressed in the picker, it closes it, as prefix a does. Written as tmux
# commands and sourced, for the braces; the install path is quoted for tmux.
tmux_quote() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\"'\"'/g")"; }
picker_key="$(get_option @agent_popup_picker_key u)"
if command -v python3 >/dev/null 2>&1; then
  picker_geometry
  snippet="$(mktemp)"
  cat >"$snippet" <<TMUX
bind-key -T prefix $(tmux_quote "$picker_key") if-shell -F '#{@agent_popup_list}' {
  run-shell -b '#{q:@agent_popup_dir}/scripts/toggle #{q:client_name} #{q:pane_id}'
} {
  if-shell -F '#{S:#{?@agent_popup_agent,1,}}' {
    set-option -wF @agent_popup_picker_client '#{client_name}'
    set-option -wF @agent_popup_picker_pane '#{pane_id}'
    new-pane ${PICKER_GEOMETRY[*]} python3 $(tmux_quote "$DIR/scripts/agents.py")
  } {
    run-shell -b '#{q:@agent_popup_dir}/scripts/choose-session #{q:client_name} #{q:pane_id}'
  }
}
TMUX
  tmux source-file "$snippet"
  rm -f "$snippet"
else
  tmux bind-key -T prefix "$picker_key" display-message 'agent-popup: the picker needs python3'
fi

# Optional toggle without the prefix, e.g. M-a. Off by default because a
# root key is taken from every program running in tmux.
root_key="$(get_option @agent_popup_root_key '')"
if [ -n "$root_key" ]; then
  bind_script root "$root_key" toggle
fi

# The agent menu, a popup, opened again at the new size when a terminal is
# resized (scripts/resize-popup). Not for a client in an agent's own
# session, which shows no menu: that would start a process for nothing.
# Hooks are arrays, and yours stay: this one goes where an earlier load put
# it, or else at the end.
hook="if-shell -F '#{@agent_popup_agent}' '' {
  run-shell -b \"#{q:@agent_popup_dir}/scripts/resize-popup #{q:hook_client}\"
}"
index="$(tmux show-hooks -g client-resized |
  sed -n 's/^client-resized\[\([0-9]*\)\] .*scripts\/resize-popup.*/\1/p' | head -n 1)"
if [ -n "$index" ]; then
  tmux set-hook -g "client-resized[$index]" "$hook"
else
  tmux set-hook -ga client-resized "$hook"
fi

# An untargeted attach prefers an unattached session, which can be an
# agent home even while its work session is open in another terminal.
attach="if-shell -F '#{&&:#{@agent_popup_agent},#{!:#{client_control_mode}}}' {
  run-shell \"#{q:@agent_popup_dir}/scripts/attach-work #{q:hook_client} #{q:session_id}\"
}"
index="$(tmux show-hooks -g client-attached |
  sed -n 's/^client-attached\[\([0-9]*\)\] .*scripts\/attach-work.*/\1/p' | head -n 1)"
if [ -n "$index" ]; then
  tmux set-hook -g "client-attached[$index]" "$attach"
else
  tmux set-hook -ga client-attached "$attach"
fi

# A shown agent's placeholder (scripts/floating.sh) goes once the agent is
# gone: it exited, or was killed with the window it was shown in. tmux runs
# no hook before a kill, so this cleans up after one. The script runs only
# while some agent is shown.
reap="if-shell -F '#{S:#{?@agent_popup_placeholder_for,1,}}' {
  run-shell -b \"#{q:@agent_popup_dir}/scripts/float-reap\"
}"
# A shown agent fits its window again when the window is resized.
fit="if-shell -F '#{P:#{?#{||:#{@agent_popup_home},#{@agent_popup_list}},1,}}' {
  run-shell -b \"#{q:@agent_popup_dir}/scripts/float-resize #{q:window_id}\"
}"
index="$(tmux show-hooks -g window-resized |
  sed -n 's/^window-resized\[\([0-9]*\)\] .*scripts\/float-resize.*/\1/p' | head -n 1)"
if [ -n "$index" ]; then
  tmux set-hook -g "window-resized[$index]" "$fit"
else
  tmux set-hook -ga window-resized "$fit"
fi

# A version briefly ran float-resize on these too: not any more.
for event in pane-exited after-kill-pane; do
  tmux show-hooks -g "$event" 2>/dev/null |
    sed -n "s/^$event\\[\\([0-9]*\\)\\] .*scripts\\/float-resize.*/\\1/p" |
    while read -r index; do tmux set-hook -gu "${event}[$index]"; done
done

for event in pane-exited window-closed; do
  index="$(tmux show-hooks -g "$event" |
    sed -n "s/^$event\\[\\([0-9]*\\)\\] .*scripts\\/float-reap.*/\\1/p" | head -n 1)"
  if [ -n "$index" ]; then
    tmux set-hook -g "${event}[$index]" "$reap"
  else
    tmux set-hook -ga "$event" "$reap"
  fi
done

# Earlier versions wrapped navigation keys for their popups (through
# scripts/passthrough, now gone), keeping each key's own binding in the
# agent-popup-keys table. Put those bindings back.
bindings="$(tmux list-keys -T prefix)"
saved="$(tmux list-keys -T agent-popup-keys 2>/dev/null)"
copied="$(mktemp)"
printf '%s\n' "$bindings" | grep 'scripts/passthrough' |
  awk '{ i = 2; if ($i == "-r") i++ } $i == "-T" { print $(i + 2) }' |
  while IFS= read -r key; do
    printf '%s\n' "$saved" |
      awk -v k="$key" '{ i = 2; if ($i == "-r") i++ } $i == "-T" && $(i + 2) == k' |
      sed -E 's/^(bind-key +(-r +)?)-T agent-popup-keys /\1-T prefix /' >"$copied"
    if [ -s "$copied" ]; then
      tmux source-file "$copied"
    else
      tmux unbind-key -T prefix "$key"
    fi
  done

# And their popups' clean-up hooks (scripts/cleanup-client, now gone).
tmux show-hooks -g client-detached 2>/dev/null |
  sed -n 's/^client-detached\[\([0-9]*\)\] .*scripts\/cleanup-client.*/\1/p' |
  while read -r index; do tmux set-hook -gu "client-detached[$index]"; done
# Apply the detached-session setting to existing agent homes on reload too.
tmux list-sessions -f '#{@agent_popup_agent}' -F '#{session_id}' 2>/dev/null |
  while read -r session; do
    tmux set-option -t "$session" destroy-unattached off
    tmux show-hooks -t "$session" client-detached 2>/dev/null |
      sed -n 's/^client-detached\[\([0-9]*\)\] .*scripts\/cleanup-client.*/\1/p' |
      while read -r index; do tmux set-hook -u -t "$session" "client-detached[$index]"; done
  done

# Keys that kill a window would take a shown agent with it (tmux runs no
# hook before a kill). Guarded, they first send the window's agents home,
# then do what they normally do. A kill typed at the command prompt or run
# by a script isn't guarded.
# The key lists are split into words, but not matched against file names.
set -f
for key in $(get_option @agent_popup_guard_keys '&'); do
  line="$(printf '%s\n' "$bindings" |
    awk -v k="$key" '{ i = 2; if ($i == "-r") i++ } $i == "-T" && $(i + 2) == k')"
  case "$line" in
  '') continue ;;
  *scripts/toggle*) ;; # guarded by an earlier load, its own binding copied
  *)
    printf '%s\n' "$line" | sed -E 's/^(bind-key +(-r +)?)-T prefix /\1-T agent-popup-keys /' >"$copied"
    tmux source-file "$copied"
    ;;
  esac
  tmux bind-key -T prefix "$key" if-shell -F '#{P:#{?@agent_popup_home,1,}}' \
    "run-shell \"#{q:@agent_popup_dir}/scripts/toggle #{q:client_name} #{q:window_id}\"" \\\; \
    switch-client -T agent-popup-keys \\\; send-keys -K "$key"
done

# Keys that used to close an agent's popup, pressed in a shown agent, hide it
# instead: prefix d would otherwise detach the whole terminal. Anywhere
# else they do what they normally do.
for key in $(get_option @agent_popup_dismiss_keys 'd'); do
  line="$(printf '%s\n' "$bindings" |
    awk -v k="$key" '{ i = 2; if ($i == "-r") i++ } $i == "-T" && $(i + 2) == k')"
  case "$line" in
  '') continue ;;
  *scripts/toggle*) ;; # wrapped by an earlier load, its own binding copied
  *)
    printf '%s\n' "$line" | sed -E 's/^(bind-key +(-r +)?)-T prefix /\1-T agent-popup-keys /' >"$copied"
    tmux source-file "$copied"
    ;;
  esac
  tmux bind-key -T prefix "$key" if-shell -F '#{@agent_popup_home}' \
    "run-shell -b \"#{q:@agent_popup_dir}/scripts/toggle #{q:client_name} #{q:pane_id}\"" \
    "switch-client -T agent-popup-keys ; send-keys -K '$key'"
done
set +f
rm -f "$copied"

# A stock split keeps its normal behavior outside an agent. Custom bindings
# can call popup-layout with their explicit target pane and axis.
if command -v python3 >/dev/null 2>&1; then
  tmux set-option -g @agent_popup_group_layout on
  for key in '%' '"'; do
    split='split-window'
    axis=v
    if [ "$key" = '%' ]; then
      split='split-window -h'
      axis=h
    fi
    command="$(tmux list-keys -T prefix "$key" |
      sed -E 's/^bind-key[[:space:]]+-T[[:space:]]+prefix[[:space:]]+[^[:space:]]+[[:space:]]+//')"
    if [ "$command" = "$split" ]; then
      tmux bind-key -T prefix "$key" if-shell -F '#{||:#{@agent_popup_home},#{@agent_popup_split_owner}}' \
        "run-shell \"#{q:@agent_popup_dir}/scripts/popup-layout split #{q:pane_id} $axis\"" "$split"
    fi
  done

  reconcile="if-shell -F '#{S:#{W:#{P:#{?#{@agent_popup_tree},1,}}}}' {
    run-shell -b \"#{q:@agent_popup_dir}/scripts/popup-layout reconcile\"
  }"
  for event in pane-exited after-kill-pane; do
    index="$(tmux show-hooks -g "$event" |
      sed -n "s/^$event\\[\\([0-9]*\\)\\] .*scripts\\/popup-layout reconcile.*/\\1/p" | head -n 1)"
    if [ -n "$index" ]; then
      tmux set-hook -g "${event}[$index]" "$reconcile"
    else
      tmux set-hook -ga "$event" "$reconcile"
    fi
  done
fi
