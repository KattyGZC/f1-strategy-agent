#!/usr/bin/env sh
# Installs the repository's systemd units as user units of the deploy user (ADR 0028), which has no
# sudo; provision.sh enables lingering, so its user manager runs the timer with nobody logged in.
# A unit is written only when its content changed, then the manager reloads and the timer restarts
# on its new schedule. The timer is enabled and started on every run, which changes nothing when
# it already is.
#
# Usage: install-units.sh UNIT_SOURCE_DIR
set -eu

source_dir="$1"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
timer=f1-refresh.timer
changed=""

mkdir -p "$unit_dir"
for unit in "$source_dir"/*.service "$source_dir"/*.timer; do
  name="$(basename "$unit")"
  if ! cmp -s "$unit" "$unit_dir/$name"; then
    cp "$unit" "$unit_dir/$name.tmp"
    mv "$unit_dir/$name.tmp" "$unit_dir/$name"
    changed="$changed $name"
  fi
done

if [ -n "$changed" ]; then
  systemctl --user daemon-reload
  echo "units: installed$changed"
fi
systemctl --user enable --now "$timer"
case "$changed" in
  *" $timer"*) systemctl --user restart "$timer" ;;
esac
