#!/bin/bash
# Keeps a running backend's memory cap in step with what the system has free:
# the cap grows when RAM frees up and shrinks when other apps need it.
# Usage: adapt-memory.sh <container name> [seconds between checks]
#
# The cap never drops below what the backend already uses, and growth past it
# goes to swap instead of getting the trainer killed. Exits with the container.
name="${1:?container name}"
interval="${2:-10}"
reserve=2048 # MiB left for the client and desktop
swap_room=8192

meminfo() { awk -v key="$1:" '$1 == key { print int($2 / 1024) }' /proc/meminfo; }

# Wait for the container (an image build can come first), then pin its ID so a
# later container with the same name gets its own watcher.
for _ in $(seq 900); do
  id="$(docker inspect -f '{{if .State.Running}}{{.Id}}{{end}}' "$name" 2>/dev/null)"
  [ -n "$id" ] && break
  sleep 2
done
[ -n "$id" ] || exit 0

total="$(meminfo MemTotal)"
last=0
while used="$(docker exec "$id" cat /sys/fs/cgroup/memory.current 2>/dev/null)"; do
  used=$((used / 1048576))
  cap=$((used + $(meminfo MemAvailable) - reserve))
  floor=$((used + 1024))
  if [ "$floor" -lt 4096 ]; then floor=4096; fi
  if [ "$cap" -lt "$floor" ]; then cap=$floor; fi
  if [ "$cap" -gt $((total - reserve)) ]; then cap=$((total - reserve)); fi
  # Skip small wobbles.
  if [ $((cap - last)) -gt 512 ] || [ $((last - cap)) -gt 512 ]; then
    docker update --memory "${cap}m" --memory-swap "$((cap + swap_room))m" "$id" >/dev/null 2>&1 && last=$cap
  fi
  sleep "$interval"
done
