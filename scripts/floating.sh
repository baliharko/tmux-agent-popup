#!/usr/bin/env bash
# Showing an agent as a floating pane (tmux 3.8). Sourced, after helpers.sh.
#
# An agent runs in a pane of its own session. To show it, the plugin opens a
# placeholder floating pane in the window the key was pressed in, centred at
# @agent_popup_width x @agent_popup_height, and swaps the agent's pane with
# it: the agent's pane floats over the window, drawn by tmux like any other
# pane, and the placeholder holds the agent's place in its session, which a
# session without a pane would not survive. Hiding swaps them back and
# closes the placeholder.
#
# The agent's home window is kept at the floating pane's size, so moving the
# pane never resizes the agent.
#
# float_query reads everything in one tmux call; each change is then made in
# as few calls as tmux allows, the swap itself in one, so an agent is never
# left half moved. Frames and titles are the floating panes' own options:
# nothing of the window's is changed.
#
# Pane options, which move with the pane:
#   @agent_popup_home          on a shown agent: its session
#   @agent_popup_return        on a shown agent: the pane that was active
#   @agent_popup_title         on a shown agent: its frame's title
#   @agent_popup_placeholder_for  on a placeholder: the agent's pane id
#   @agent_popup_at            on a hidden agent that had panes beside it:
#                              "<x> <y> <width> <height>" of its frame, from
#                              the top left of its room
#   @agent_popup_beside        on such a pane, kept in a window of the
#                              agent's session while it's hidden: "<agent
#                              pane> <x> <y> <width> <height>", the same way
# Session option @agent_popup_stashed is on while an agent session keeps
# panes that were beside its agent.
# Session option @agent_popup_used orders sessions by use: the value of the
# global counter @agent_popup_seq when the session was last shown.

# float_fields <line> <count>
# Splits <line> at single spaces into FIELD1 to FIELD<count>; the last takes
# the rest, spaces and all (a directory). In memory: bash 3.2 reads a pipe or
# here-string a byte at a time, through a temporary file.
float_fields() {
  local line="$1" i=1
  while [ "$i" -lt "$2" ]; do
    eval "FIELD$i=\${line%% *}"
    line="${line#* }"
    i=$((i + 1))
  done
  eval "FIELD$2=\$line"
}

# float_query <pane>
# One tmux call; fails if <pane> is gone. Sets IN_AGENT (1 if <pane> is in an agent's own session),
# WINDOW, WSESSION, WW and WH (<pane>'s window, its session and size), PANE_DIR (the pane's
# directory), OPT_W, OPT_H, BORDER and BSTYLE (the frame's options), SHOWN
# (the agents shown in the window, a line each: "<pane> <session> <width>
# <height> <return pane>"), PICKER and PICKER_RETURN (the picker open in
# the window, agents.py, and the pane it was opened from) and SESSIONS (every agent session, a line each:
# "<used> <agent> <session> <pane> <placeholder for> <labelled> <stashed>
# <dir>",
# where <pane> is the session's pane, a placeholder while the agent is
# shown).
float_query() {
  local out line
  SHOWN='' SESSIONS='' PICKER='' PICKER_RETURN='' WINDOW=''
  # shellcheck disable=SC2034 # for the scripts that source this
  IN_AGENT=0 WSESSION='' WW=0 WH=0 OPT_W=90% OPT_H=90% BORDER=rounded BSTYLE=fg=green PANE_DIR=''
  # The border style on a line of its own: a style can hold spaces.
  out="$(tmux display-message -p -t "$1" "W #{?@agent_popup_agent,1,0} #{window_id} #{session_id} #{window_width} #{window_height} \
#{?@agent_popup_width,#{@agent_popup_width},90%%} #{?@agent_popup_height,#{@agent_popup_height},90%%} \
#{?@agent_popup_border,#{@agent_popup_border},rounded} #{pane_current_path}" \; \
    display-message -p -t "$1" 'B #{?@agent_popup_border_style,#{@agent_popup_border_style},fg=green}' \; \
    list-panes -t "$1" -f '#{@agent_popup_home}' \
    -F 'F #{pane_id} #{@agent_popup_home} #{pane_width} #{pane_height} #{@agent_popup_return}' \; \
    list-panes -t "$1" -f '#{@agent_popup_list}' -F 'P #{pane_id} #{@agent_popup_picker_pane}' \; \
    list-sessions -f '#{@agent_popup_agent}' \
    -F 'S #{?@agent_popup_used,#{@agent_popup_used},0} #{@agent_popup_agent} #{session_name} #{pane_id} #{?@agent_popup_placeholder_for,#{@agent_popup_placeholder_for},-} #{?@agent_popup_label,1,0} #{?@agent_popup_stashed,1,0} #{@agent_popup_path}')"
  out+=$'\n'
  while [ -n "$out" ]; do
    line="${out%%$'\n'*}" out="${out#*$'\n'}"
    case "$line" in
    'W '*)
      float_fields "${line#W }" 9
      # shellcheck disable=SC2034 # for the scripts that source this
      IN_AGENT="$FIELD1" WINDOW="$FIELD2" WSESSION="$FIELD3" WW="$FIELD4" WH="$FIELD5"
      # shellcheck disable=SC2034 # for the scripts that source this
      OPT_W="$FIELD6" OPT_H="$FIELD7" BORDER="$FIELD8" PANE_DIR="$FIELD9"
      ;;
    'B '*) BSTYLE="${line#B }" ;;
    'F '*) SHOWN+="${line#F }"$'\n' ;;
    'P '*) float_fields "${line#P }" 2 && PICKER="$FIELD1" PICKER_RETURN="$FIELD2" ;;
    'S '*) SESSIONS+="${line#S }"$'\n' ;;
    esac
  done
  # Gone in the meantime: callers stop there.
  [ -n "$WINDOW" ]
}

# float_each <lines> <count> <function>
# Calls <function> with FIELD1 to FIELD<count> set, for each line; stops
# when it returns 0.
float_each() {
  local rest="$1"
  while [ -n "$rest" ]; do
    float_fields "${rest%%$'\n'*}" "$2"
    rest="${rest#*$'\n'}"
    "$3" && return 0
  done
  return 1
}

# float_session <session>
# Sets AGENT_PANE (the agent's pane, wherever it is), PLACEHOLDER (its
# placeholder, or nothing when it's at home) and STASHED (1 if the session
# keeps panes that were beside the agent), from SESSIONS.
float_session() {
  AGENT_PANE='' PLACEHOLDER='' STASHED=0 WANTED="$1"
  float_each "$SESSIONS" 8 float_session_match
}
float_session_match() {
  [ "$FIELD3" = "$WANTED" ] || return 1
  STASHED="$FIELD7"
  if [ "$FIELD5" = - ]; then
    AGENT_PANE="$FIELD4"
  else
    AGENT_PANE="$FIELD5" PLACEHOLDER="$FIELD4"
  fi
}

# float_hide <agent pane> <session> <width> <height> <return pane>
# Puts a shown agent back in its session and closes its placeholder; focus
# goes back to <return pane>. Needs SESSIONS.
float_hide() {
  local back=()
  if ! float_session "$2"; then
    # Its session is gone (killed by hand while it was shown): there's no
    # home to go back to, so it stays, an ordinary pane of the window.
    tmux set-option -pu -t "$1" @agent_popup_home \; \
      set-option -pu -t "$1" @agent_popup_return \; \
      set-option -pu -t "$1" @agent_popup_title 2>/dev/null || :
    return 0
  fi
  [ -n "$PLACEHOLDER" ] || return 0
  case "$5" in %*) back=(\; select-pane -t "$5") ;; esac
  float_stash_cmds "$1" "$2"
  # The home window takes the agent's present size first: no resize.
  tmux resize-window -t "=$2:" -x "$3" -y "$4" \; \
    swap-pane -d -s "$1" -t "$PLACEHOLDER" \; \
    kill-pane -t "$PLACEHOLDER" \; \
    set-option -pu -t "$1" @agent_popup_home \; \
    set-option -pu -t "$1" @agent_popup_return \; \
    set-option -pu -t "$1" @agent_popup_title ${STASH[@]+"${STASH[@]}"} \
    ${back[@]+"${back[@]}"} 2>/dev/null || :
}

# float_beside <agent pane>
# Sets BESIDE to the floating panes that share a shown agent's room, its
# place in the window (float_size): a pane split off it, say, which tmux
# puts next to it. A line each: "<pane> <x> <y> <width> <height>", frames
# included, from the room's top left. Sets AGENT_AT to the agent's own, the
# same way. Its own tmux call: the agent may be shown in another window.
float_beside() {
  local out line pane floating mine x y w h FLOAT_W FLOAT_H FLOAT_X FLOAT_Y WW WH
  BESIDE='' AGENT_AT=''
  out="$(tmux display-message -p -t "$1" '#{window_width} #{window_height}' \; \
    list-panes -t "$1" -f '#{pane_floating_flag}' -F '#{pane_id} #{?#{||:#{@agent_popup_home},#{||:#{@agent_popup_list},#{@agent_popup_placeholder_for}}},1,0} #{pane_left} #{pane_top} #{pane_width} #{pane_height}')" ||
    return 1
  WW="${out%% *}" out="${out#* }"
  WH="${out%%$'\n'*}" out="${out#*$'\n'}"$'\n'
  float_size
  while [ -n "$out" ]; do
    line="${out%%$'\n'*}" out="${out#*$'\n'}"
    [ -n "$line" ] || continue
    read -r pane mine x y w h <<EOF
$line
EOF
    # A pane's left and top are inside its frame; its size, without it.
    x=$((x - 1)) y=$((y - 1)) w=$((w + 2)) h=$((h + 2))
    if [ "$pane" = "$1" ]; then
      AGENT_AT="$((x - FLOAT_X)) $((y - FLOAT_Y)) $w $h"
    elif [ "$mine" = 0 ] && [ "$x" -lt $((FLOAT_X + FLOAT_W)) ] && [ $((x + w)) -gt "$FLOAT_X" ] &&
      [ "$y" -lt $((FLOAT_Y + FLOAT_H)) ] && [ $((y + h)) -gt "$FLOAT_Y" ]; then
      BESIDE+="$pane $((x - FLOAT_X)) $((y - FLOAT_Y)) $w $h"$'\n'
    fi
  done
}

# float_stash_cmds <agent pane> <session>
# Sets STASH to the tmux commands, each after a ";", that take the panes
# beside a shown agent (float_beside) into windows of its session as it's
# hidden, each at its size, noting where they were; float_unstash brings
# them back. Makes the windows, with their own placeholders: the pane is
# swapped with one, which then closes. Nothing if there are none.
float_stash_cmds() {
  local cmds=() made line pane x y w h held
  STASH=()
  float_beside "$1" && [ -n "$BESIDE" ] || return 0
  line="$BESIDE"
  while [ -n "$line" ]; do
    [ ${#cmds[@]} -eq 0 ] || cmds+=(\;)
    cmds+=(new-window -d -a -t "=$2:" -P -F '#{pane_id}' 'exec sleep 2147483647')
    line="${line#*$'\n'}"
  done
  made="$(tmux "${cmds[@]}")" || return 0
  line="$BESIDE"
  while [ -n "$line" ] && [ -n "$made" ]; do
    read -r pane x y w h <<EOF
${line%%$'\n'*}
EOF
    held="${made%%$'\n'*}"
    line="${line#*$'\n'}" made="${made#"$held"}" made="${made#$'\n'}"
    STASH+=(\; set-option -p -t "$pane" @agent_popup_beside "$1 $x $y $w $h"
      \; set-option -w -t "$held" window-size manual
      \; resize-window -t "$held" -x $((w - 2)) -y $((h - 2))
      \; swap-pane -d -s "$pane" -t "$held"
      \; kill-pane -t "$held")
  done
  STASH+=(\; set-option -p -t "$1" @agent_popup_at "$AGENT_AT"
    \; set-option -t "=$2:" @agent_popup_stashed 1)
  STASHED=1
}

# float_unstash <session> <agent pane>
# After float_show: the panes that were beside the agent come back around
# it, where they were in its room, as far as the window allows. Needs
# float_size's place for the room.
float_unstash() {
  local out cmds=() line pane x y w h made="" held lines="$BORDER"
  [ "$lines" != rounded ] || lines=single
  out="$(tmux list-panes -s -t "=$1" -f '#{@agent_popup_beside}' -F '#{pane_id} #{@agent_popup_beside}')"
  out="${out:+$out$'\n'}"
  # A placeholder for each where it goes, in one call...
  line="$out"
  while [ -n "$line" ]; do
    read -r pane _ x y w h <<EOF
${line%%$'\n'*}
EOF
    line="${line#*$'\n'}"
    x=$((FLOAT_X + x)) y=$((FLOAT_Y + y))
    [ "$x" -le $((WW - w)) ] || x=$((WW - w))
    [ "$y" -le $((WH - h)) ] || y=$((WH - h))
    [ "$x" -ge 0 ] || x=0
    [ "$y" -ge 0 ] || y=0
    [ ${#cmds[@]} -eq 0 ] || cmds+=(\;)
    cmds+=(new-pane -d -P -F '#{pane_id}' -t "$WINDOW" -x "$w" -y "$h" -X "$x" -Y "$y"
      -B "$lines" -S "$BSTYLE" -R "$BSTYLE" 'exec sleep 2147483647')
  done
  [ ${#cmds[@]} -eq 0 ] || made="$(tmux "${cmds[@]}")" || made=''
  # ... then each pane swapped into its place, in another.
  cmds=()
  line="$out"
  while [ -n "$line" ] && [ -n "$made" ]; do
    pane="${line%% *}"
    held="${made%%$'\n'*}"
    line="${line#*$'\n'}" made="${made#"$held"}" made="${made#$'\n'}"
    cmds+=(swap-pane -d -s "$pane" -t "$held" \; kill-pane -t "$held" \;
      set-option -pu -t "$pane" @agent_popup_beside \;)
  done
  tmux ${cmds[@]+"${cmds[@]}"} set-option -pu -t "$2" @agent_popup_at \; \
    set-option -u -t "=$1:" @agent_popup_stashed \; \
    select-pane -t "$2" 2>/dev/null || :
}

# float_hide_shown
# Hides the agents float_query found shown in the window, and closes the
# picker open there: whichever the window shows. Fails if neither.
float_hide_shown() {
  if [ -n "$PICKER" ]; then
    # Its process ends with its pane; it holds nothing to put back.
    tmux kill-pane -t "$PICKER" 2>/dev/null
    case "$PICKER_RETURN" in %*) tmux select-pane -t "$PICKER_RETURN" 2>/dev/null ;; esac
    [ -n "$SHOWN" ] || return 0
  fi
  [ -n "$SHOWN" ] || return 1
  float_each "$SHOWN" 5 float_hide_one
  return 0
}
float_hide_one() {
  float_hide "$FIELD1" "$FIELD2" "$FIELD3" "$FIELD4" "$FIELD5"
  return 1 # on to the next
}

# float_recent <dir> [<agent>]
# Sets RECENT to the agent session used last in <dir> (of <agent>, if
# given), from SESSIONS, or nothing; RECENT_AGENT to its agent,
# RECENT_LABELLED to 1 if it has a label.
float_recent() {
  # shellcheck disable=SC2034 # for the scripts that source this
  RECENT='' RECENT_AGENT='' RECENT_LABELLED='' WANTED="$1" WANTED_AGENT="${2:-}" BEST=-1
  float_each "$SESSIONS" 8 float_recent_match || :
}
float_recent_match() {
  if [ "$FIELD8" = "$WANTED" ] && [ "$FIELD1" -gt "$BEST" ] &&
    { [ -z "$WANTED_AGENT" ] || [ "$FIELD2" = "$WANTED_AGENT" ]; }; then
    # shellcheck disable=SC2034 # for the scripts that source this
    BEST="$FIELD1" RECENT="$FIELD3" RECENT_AGENT="$FIELD2" RECENT_LABELLED="$FIELD6"
  fi
  return 1
}

# float_size
# Sets FLOAT_W, FLOAT_H, FLOAT_X and FLOAT_Y to a shown agent's frame in a
# window of WW x WH: @agent_popup_width x @agent_popup_height, centred.
float_size() {
  local w="$OPT_W" h="$OPT_H"
  case "$w" in *%) w=$((WW * ${w%\%} / 100)) ;; esac
  case "$h" in *%) h=$((WH * ${h%\%} / 100)) ;; esac
  [ "$w" -le "$WW" ] || w="$WW"
  [ "$h" -le "$WH" ] || h="$WH"
  [ "$w" -ge 10 ] || w=10
  [ "$h" -ge 5 ] || h=5
  FLOAT_W="$w" FLOAT_H="$h" FLOAT_X=$(((WW - w) / 2)) FLOAT_Y=$(((WH - h) / 2))
}

# float_fit
# Fits the agents float_query found shown in the window, and the picker, to
# the window's present size: after a resize, or after a pane split off the
# agent closed (tmux gives its room back to no one). Not while another
# floating pane shares the window, a split of the agent's say: they share
# the agent's room, and fitting it would cover the other.
float_fit() {
  local pane floating home list pickers=''
  while read -r pane floating home list; do
    [ "$floating" = 1 ] || continue
    if [ "$list" = 1 ]; then
      pickers+="$pane "
    elif [ "$home" = 0 ]; then
      return 0
    fi
  done < <(tmux list-panes -t "$WINDOW" \
    -F '#{pane_id} #{pane_floating_flag} #{?@agent_popup_home,1,0} #{?@agent_popup_list,1,0}')
  float_size
  [ -z "$SHOWN" ] || float_each "$SHOWN" 5 float_fit_one || :
  # The picker, which is where a shown agent would be.
  for pane in $pickers; do FIELD1="$pane" float_fit_one; done
}
float_fit_one() {
  # A floating pane's size, like new-pane's, includes its frame.
  tmux resize-pane -t "$FIELD1" -x "$FLOAT_W" -y "$FLOAT_H" \; \
    move-pane -t "$FIELD1" -X "$FLOAT_X" -Y "$FLOAT_Y" 2>/dev/null || :
  return 1
}

# float_show <session> <pane>
# Shows the agent of <session> floating over <pane>'s window, focused,
# after float_query <pane>. One shown elsewhere moves here. Titled with the
# session's @agent_popup_label (open-agent sets it).
float_show() {
  local session="$1" pane="$2" w h x y at lines
  # One agent shown per window: one shown here goes home first, and focus
  # comes back to the pane under it, not to that agent.
  if [ -n "$SHOWN" ]; then
    float_fields "${SHOWN%%$'\n'*}" 5
    case "$FIELD5" in %*) pane="$FIELD5" ;; esac
    float_hide_shown
    float_query "$pane"
  fi
  float_session "$session" || return 1
  if [ -n "$PLACEHOLDER" ]; then
    # Shown somewhere: put it back first. Its size is the home window's.
    float_fields "$(tmux display-message -p -t "$AGENT_PANE" '#{pane_width} #{pane_height}')" 2
    float_hide "$AGENT_PANE" "$session" "$FIELD1" "$FIELD2" ''
    PLACEHOLDER=''
  fi
  float_size
  w="$FLOAT_W" h="$FLOAT_H" x="$FLOAT_X" y="$FLOAT_Y"
  # Hidden with panes beside it: where it was in its room, at its size then.
  if [ "$STASHED" = 1 ]; then
    at="$(tmux display-message -p -t "$AGENT_PANE" '#{@agent_popup_at}')"
    if [ -n "$at" ]; then
      read -r x y w h <<EOF
$at
EOF
      x=$((FLOAT_X + x)) y=$((FLOAT_Y + y))
      [ "$x" -le $((WW - w)) ] || x=$((WW - w))
      [ "$y" -le $((WH - h)) ] || y=$((WH - h))
      [ "$x" -ge 0 ] || x=0
      [ "$y" -ge 0 ] || y=0
    fi
  fi
  # Pane borders have no "rounded" (popup borders do).
  lines="$BORDER"
  [ "$lines" != rounded ] || lines=single
  # The new pane becomes the window's active one, so "$WINDOW" is it until
  # the swap. The counter orders sessions by use without asking the clock.
  tmux set-option -w -t "=$session:" window-size manual \; \
    resize-window -t "=$session:" -x $((w - 2)) -y $((h - 2)) \; \
    new-pane -t "$WINDOW" -x "$w" -y "$h" -X "$x" -Y "$y" \
    -B "$lines" -S "$BSTYLE" -R "$BSTYLE" 'exec sleep 2147483647' \; \
    set-option -p -t "$WINDOW" @agent_popup_placeholder_for "$AGENT_PANE" \; \
    set-option -p -t "$AGENT_PANE" @agent_popup_home "$session" \; \
    set-option -p -t "$AGENT_PANE" pane-border-lines "$lines" \; \
    set-option -p -t "$AGENT_PANE" pane-border-style "$BSTYLE" \; \
    set-option -p -t "$AGENT_PANE" pane-active-border-style "$BSTYLE" \; \
    set-option -p -t "$AGENT_PANE" remain-on-exit off \; \
    set-option -p -t "$AGENT_PANE" @agent_popup_return "$pane" \; \
    set-option -p -F -t "$AGENT_PANE" @agent_popup_title \
    $'\356\202\263 #{?@agent_popup_label,#{@agent_popup_label},#{@agent_popup_agent}} \356\202\261' \; \
    set-option -gF @agent_popup_seq '#{e|+:#{?@agent_popup_seq,#{@agent_popup_seq},0},1}' \; \
    set-option -F -t "=$session:" @agent_popup_used '#{@agent_popup_seq}' \; \
    set-option -p -t "$AGENT_PANE" pane-border-status top-floating \; \
    set-option -p -t "$AGENT_PANE" pane-border-format \
    '#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}' \; \
    swap-pane -d -s "$AGENT_PANE" -t "$WINDOW" \; \
    select-pane -t "$AGENT_PANE" \; \
    kill-session -C -t "=$session"
  [ "$STASHED" != 1 ] || float_unstash "$session" "$AGENT_PANE"
}

# float_create <session> <pane> <dir> <command> [<tmux command>...]
# Starts an agent in a new session, shown floating over <pane>'s window from
# the start: an agent asks the terminal for its colours as it starts, and
# tmux answers only for a pane in a window a terminal shows. The session gets
# the placeholder. The tmux commands (each after a ";") go in the same call,
# for the session's options. Sets CREATED to the agent's pane, after
# float_query <pane>.
float_create() {
  local session="$1" pane="$2" dir="$3" cmd="$4" lines
  shift 4
  CREATED=''
  if [ -n "$SHOWN" ]; then
    float_fields "${SHOWN%%$'\n'*}" 5
    case "$FIELD5" in %*) pane="$FIELD5" ;; esac
    float_hide_shown
    float_query "$pane"
  fi
  float_size
  lines="$BORDER"
  [ "$lines" != rounded ] || lines=single
  CREATED="$(tmux new-session -d -s "$session" -c "$dir" -x $((FLOAT_W - 2)) -y $((FLOAT_H - 2)) \
    'exec sleep 2147483647' \; \
    set-option -w -t "=$session:" window-size manual "$@" \; \
    new-pane -P -F '#{pane_id}' -t "$WINDOW" -c "$dir" -x "$FLOAT_W" -y "$FLOAT_H" \
    -X "$FLOAT_X" -Y "$FLOAT_Y" -B "$lines" -S "$BSTYLE" -R "$BSTYLE" "$cmd")" || return 1
  tmux set-option -p -t "=$session:" @agent_popup_placeholder_for "$CREATED" \; \
    set-option -p -t "$CREATED" @agent_popup_home "$session" \; \
    set-option -p -t "$CREATED" remain-on-exit off \; \
    set-option -p -t "$CREATED" @agent_popup_return "$pane" \; \
    set-option -p -t "$CREATED" @agent_popup_title \
    "$(printf '\356\202\263 %s \356\202\261' "$(tmux display-message -p -t "=$session:" '#{@agent_popup_label}')")" \; \
    set-option -gF @agent_popup_seq '#{e|+:#{?@agent_popup_seq,#{@agent_popup_seq},0},1}' \; \
    set-option -F -t "=$session:" @agent_popup_used '#{@agent_popup_seq}' \; \
    set-option -p -t "$CREATED" pane-border-status top-floating \; \
    set-option -p -t "$CREATED" pane-border-format \
    '#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}' 2>/dev/null || CREATED=''
}
