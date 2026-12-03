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
# <height> <return pane> <has splits>"), PICKER and PICKER_RETURN (the picker open in
# the window, agents.py, and the pane it was opened from) and SESSIONS (every agent session, a line each:
# "<used> <agent> <session> <pane> <placeholder for> <labelled> <has splits> <dir>",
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
    -F 'F #{pane_id} #{@agent_popup_home} #{pane_width} #{pane_height} #{?@agent_popup_return,#{@agent_popup_return},-} #{?@agent_popup_tree,1,0}' \; \
    list-panes -t "$1" -f '#{@agent_popup_list}' -F 'P #{pane_id} #{@agent_popup_picker_pane}' \; \
    list-sessions -f '#{@agent_popup_agent}' \
    -F 'S #{?@agent_popup_used,#{@agent_popup_used},0} #{@agent_popup_agent} #{session_name} #{pane_id} #{?@agent_popup_placeholder_for,#{@agent_popup_placeholder_for},-} #{?@agent_popup_label,1,0} #{?@agent_popup_tree,1,0} #{@agent_popup_path}')"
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
# Sets AGENT_PANE (the agent's pane, wherever it is) and PLACEHOLDER (its
# placeholder, or nothing when it's at home), from SESSIONS.
float_session() {
  AGENT_PANE='' PLACEHOLDER='' GROUPED=0 WANTED="$1"
  float_each "$SESSIONS" 8 float_session_match
}
float_session_match() {
  [ "$FIELD3" = "$WANTED" ] || return 1
  GROUPED="$FIELD7"
  if [ "$FIELD5" = - ]; then
    AGENT_PANE="$FIELD4"
  else
    AGENT_PANE="$FIELD5" PLACEHOLDER="$FIELD4"
  fi
}

# float_hide <agent pane> <session> <width> <height> <return pane> <has splits>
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
  # The home window takes the agent's present size first: no resize.
  if [ "$6" = 1 ]; then
    "$DIR/popup-layout" stash "$1" || return 1
  fi
  tmux resize-window -t "=$2:" -x "$3" -y "$4" \; \
    swap-pane -d -s "$1" -t "$PLACEHOLDER" \; \
    kill-pane -t "$PLACEHOLDER" \; \
    set-option -pu -t "$1" @agent_popup_home \; \
    set-option -pu -t "$1" @agent_popup_return \; \
    set-option -pu -t "$1" @agent_popup_title ${back[@]+"${back[@]}"} 2>/dev/null || :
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
  float_each "$SHOWN" 6 float_hide_one
  return 0
}
float_hide_one() {
  float_hide "$FIELD1" "$FIELD2" "$FIELD3" "$FIELD4" "$FIELD5" "$FIELD6"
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
# the window's present size, after a resize.
float_fit() {
  local pane list
  float_size
  [ -z "$SHOWN" ] || float_each "$SHOWN" 6 float_fit_one || :
  # The picker, which is where a shown agent would be.
  while read -r pane list; do
    [ "$list" != on ] || FIELD1="$pane" FIELD6=0 float_fit_one
  done < <(tmux list-panes -t "$WINDOW" -F '#{pane_id} #{@agent_popup_list}')
}
float_fit_one() {
  # A floating pane's size, like new-pane's, includes its frame.
  if [ "$FIELD6" = 1 ]; then
    "$DIR/popup-layout" fit "$FIELD1" 2>/dev/null || :
  else
    tmux resize-pane -t "$FIELD1" -x "$FLOAT_W" -y "$FLOAT_H" \; \
      move-pane -t "$FIELD1" -X "$FLOAT_X" -Y "$FLOAT_Y" 2>/dev/null || :
  fi
  return 1
}

# float_show <session> <pane>
# Shows the agent of <session> floating over <pane>'s window, focused,
# after float_query <pane>. One shown elsewhere moves here. Titled with the
# session's @agent_popup_label (open-agent sets it).
float_show() {
  local session="$1" pane="$2" w h lines grouped
  # One agent shown per window: one shown here goes home first, and focus
  # comes back to the pane under it, not to that agent.
  if [ -n "$SHOWN" ]; then
    float_fields "${SHOWN%%$'\n'*}" 6
    case "$FIELD5" in %*) pane="$FIELD5" ;; esac
    float_hide_shown
    float_query "$pane"
  fi
  float_session "$session" || return 1
  grouped="$GROUPED"
  if [ -n "$PLACEHOLDER" ]; then
    # Shown somewhere: put it back first. Its size is the home window's.
    float_fields "$(tmux display-message -p -t "$AGENT_PANE" '#{pane_width} #{pane_height} #{?@agent_popup_tree,1,0}')" 3
    grouped="$FIELD3"
    float_hide "$AGENT_PANE" "$session" "$FIELD1" "$FIELD2" '' "$grouped" || return
    PLACEHOLDER=''
  fi
  float_size
  w="$FLOAT_W" h="$FLOAT_H"
  # Pane borders have no "rounded" (popup borders do).
  lines="$BORDER"
  [ "$lines" != rounded ] || lines=single
  # The new pane becomes the window's active one, so "$WINDOW" is it until
  # the swap. The counter orders sessions by use without asking the clock.
  tmux set-option -w -t "=$session:" window-size manual \; \
    resize-window -t "=$session:" -x $((w - 2)) -y $((h - 2)) \; \
    new-pane -t "$WINDOW" -x "$w" -y "$h" -X $(((WW - w) / 2)) -Y $(((WH - h) / 2)) \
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
    set-option -t "=$session:" @agent_popup_work_session "$WSESSION" \; \
    set-option -F -t "=$session:" @agent_popup_used '#{@agent_popup_seq}' \; \
    set-option -p -t "$AGENT_PANE" pane-border-status top-floating \; \
    set-option -p -t "$AGENT_PANE" pane-border-format \
    '#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}' \; \
    swap-pane -d -s "$AGENT_PANE" -t "$WINDOW" \; \
    select-pane -t "$AGENT_PANE" \; \
    kill-session -C -t "=$session" || return
  [ "$grouped" != 1 ] || "$DIR/popup-layout" restore "$AGENT_PANE"
}

# float_create <session> <pane> <dir> <command> [<tmux command>...]
# Starts an agent in a new session, shown floating over <pane>'s window from
# the start: an agent asks the terminal for its colours as it starts, and
# tmux answers only for a pane in a window a terminal shows. The session gets
# the placeholder. The tmux commands (each after a ";") go in the same call,
# for the session's options. Sets CREATED to the agent's pane, after
# float_query <pane>.
float_create() {
  local session="$1" pane="$2" dir="$3" cmd="$4" lines result rc=0
  shift 4
  CREATED='' CREATED_HOME=''
  if [ -n "$SHOWN" ]; then
    float_fields "${SHOWN%%$'\n'*}" 6
    case "$FIELD5" in %*) pane="$FIELD5" ;; esac
    float_hide_shown
    float_query "$pane"
  fi
  float_size
  lines="$BORDER"
  [ "$lines" != rounded ] || lines=single
  result="$(tmux new-session -P -F '#{session_id}' -d -s "$session" -c "$dir" -x $((FLOAT_W - 2)) -y $((FLOAT_H - 2)) \
    'exec sleep 2147483647' \; \
    set-option -w -t "=$session:" window-size manual "$@" \; \
    new-pane -P -F '#{pane_id}' -t "$WINDOW" -c "$dir" -x "$FLOAT_W" -y "$FLOAT_H" \
    -X "$FLOAT_X" -Y "$FLOAT_Y" -B "$lines" -S "$BSTYLE" -R "$BSTYLE" "$cmd")" || rc=$?
  # new-session prints its immutable ID even if a later command fails.
  # shellcheck disable=SC2034 # open-agent cleans up this session by ID
  CREATED_HOME="${result%%$'\n'*}"
  [[ "$result" != *$'\n'* ]] || CREATED="${result#*$'\n'}"
  [ "$rc" = 0 ] && [ -n "$CREATED" ] || return 1
  tmux set-option -p -t "=$session:" @agent_popup_placeholder_for "$CREATED" \; \
    set-option -p -t "$CREATED" @agent_popup_home "$session" \; \
    set-option -p -t "$CREATED" remain-on-exit off \; \
    set-option -p -t "$CREATED" @agent_popup_return "$pane" \; \
    set-option -p -t "$CREATED" @agent_popup_title \
    "$(printf '\356\202\263 %s \356\202\261' "$(tmux display-message -p -t "=$session:" '#{@agent_popup_label}')")" \; \
    set-option -gF @agent_popup_seq '#{e|+:#{?@agent_popup_seq,#{@agent_popup_seq},0},1}' \; \
    set-option -t "=$session:" @agent_popup_work_session "$WSESSION" \; \
    set-option -F -t "=$session:" @agent_popup_used '#{@agent_popup_seq}' \; \
    set-option -p -t "$CREATED" pane-border-status top-floating \; \
    set-option -p -t "$CREATED" pane-border-format \
    '#{?@agent_popup_title,#{@agent_popup_title},#{pane_title}}' 2>/dev/null
}
