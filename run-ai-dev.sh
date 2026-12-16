#!/bin/bash
set -e
SCRIPT_DIR=$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )

# Sizes left empty are filled in after argument parsing (see "Default sizes").
BUILD_FLAG=""
# Attached by default so Ctrl+C stops the container. Use --detach for background.
DETACH_FLAG=""
BATCH_SIZE=""
MEMORY_LIMIT=""
SHM_SIZE=""
SWAP_LIMIT=""
# Default: long-lived training server. Override for one-shot jobs, e.g.
# --train-args='train --levels "Ai Test #1" --cycles 1 --episodes-per-cycle 24 --agent ppo_delver'
TRAIN_ARGS='serve --host 0.0.0.0 --port 8001'
# GPU mode: auto (GPU if usable, else CPU), cpu, or gpu. Env AI_GPU overrides.
GPU_MODE="${AI_GPU:-auto}"
# Seconds to wait for GET /init in --detach mode (first run compiles Rust).
HEALTH_TIMEOUT="${AI_HEALTH_TIMEOUT:-180}"
CONTAINER_NAME="${AI_CONTAINER_NAME:-ai-delver-intelligence}"
export AI_CONTAINER_NAME="${CONTAINER_NAME}"

# Argument Parsing
for arg in "$@"; do
  case $arg in
    --build)
      BUILD_FLAG="--build"
      shift
      ;;
    --detach|--detached)
      # Background mode (agent/CI). Health-checks /init then exits the script.
      DETACH_FLAG="-d"
      shift
      ;;
    --cpu)
      GPU_MODE="cpu"
      shift
      ;;
    --gpu)
      GPU_MODE="gpu"
      shift
      ;;
    --attach)
      DETACH_FLAG=""
      shift
      ;;
    --batch-size=*)
      BATCH_SIZE="${arg#*=}"
      shift
      ;;
    --memory=*)
      MEMORY_LIMIT="${arg#*=}"
      shift
      ;;
    --shm=*)
      SHM_SIZE="${arg#*=}"
      shift
      ;;
    --swap=*)
      SWAP_LIMIT="${arg#*=}"
      shift
      ;;
    --train-args=*)
      TRAIN_ARGS="${arg#*=}"
      shift
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 1
      ;;
  esac
done

# Default sizes, for whatever was not passed. Batch size comes from the trainer
# config. Memory is a cap: the RAM free at launch minus 2 GB for the client and
# desktop, kept within 4-16 GB; swap (total) adds a quarter on top, and shm is a
# quarter of it (at most 4 GB).
if [ -z "$BATCH_SIZE" ]; then
  BATCH_SIZE="$(sed -nE 's/^env_batch_size *= *([0-9]+).*/\1/p' "${SCRIPT_DIR}/intelligence/config.toml")"
  BATCH_SIZE="${BATCH_SIZE:-38}"
fi
# An automatic cap keeps following free RAM while the backend runs.
ADAPT_MEMORY=""
if [ -z "$MEMORY_LIMIT" ]; then
  ADAPT_MEMORY="1"
  mem=$(( $(awk '/^MemAvailable:/ { printf "%d", $2 / 1048576 }' /proc/meminfo) - 2 ))
  if [ "$mem" -lt 4 ]; then mem=4; elif [ "$mem" -gt 16 ]; then mem=16; fi
  MEMORY_LIMIT="${mem}G"
fi
# Derive from the final memory cap, so swap is never below a --memory override.
if [[ "$MEMORY_LIMIT" =~ ^([0-9]+)[Gg]$ ]]; then
  mem="${BASH_REMATCH[1]}"
  shm=$(( mem / 4 ))
  if [ "$shm" -gt 4 ]; then shm=4; elif [ "$shm" -lt 1 ]; then shm=1; fi
  SWAP_LIMIT="${SWAP_LIMIT:-$(( mem + mem / 4 ))G}"
  SHM_SIZE="${SHM_SIZE:-${shm}g}"
else
  SWAP_LIMIT="${SWAP_LIMIT:-$MEMORY_LIMIT}"
  SHM_SIZE="${SHM_SIZE:-2g}"
fi

# TRAIN_ARGS is exported into the container (not written to .env — '#' would comment).
# Compose evals it so quotes around spaced level names survive.
export TRAIN_ARGS

# GPU detection. A card alone is not enough: the Docker override needs the
# "nvidia" runtime.
if [ "$GPU_MODE" = "auto" ]; then
  GPU_MODE="cpu"
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    if [[ "$(docker info --format '{{range $name, $_ := .Runtimes}}{{$name}} {{end}}' 2>/dev/null)" == *nvidia* ]]; then
      GPU_MODE="gpu"
    else
      echo "⚠️  NVIDIA GPU found, but Docker has no nvidia runtime. Install the NVIDIA Container Toolkit to train on the GPU."
    fi
  fi
fi
if [ "$GPU_MODE" = "gpu" ]; then
  echo "✅ Using the NVIDIA GPU."
  export BASE_IMAGE_VAR="rust:1.88-bookworm"
  export TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu126}"
  COMPOSE_FILES="-f docker/docker-compose.yml -f docker/docker-compose.nvidia.yml"
else
  echo "⚠️  Starting in CPU-only mode."
  export BASE_IMAGE_VAR="rust:1.88-bookworm"
  export TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cpu}"
  COMPOSE_FILES="-f docker/docker-compose.yml"
fi

# Generate .env file
echo "⚙️  Generating .env file with permissions and config..."
ENV_FILE_PATH="${SCRIPT_DIR}/.env"

echo "UID=$(id -u)" > ${ENV_FILE_PATH}
echo "GID=$(id -g)" >> ${ENV_FILE_PATH}
echo "AI_BATCH_SIZE=${BATCH_SIZE}" >> ${ENV_FILE_PATH}
echo "AI_MEMORY_LIMIT=${MEMORY_LIMIT}" >> ${ENV_FILE_PATH}
echo "AI_SHM_SIZE=${SHM_SIZE}" >> ${ENV_FILE_PATH}
echo "AI_SWAP_LIMIT=${SWAP_LIMIT}" >> ${ENV_FILE_PATH}
echo "BASE_IMAGE=${BASE_IMAGE_VAR}" >> ${ENV_FILE_PATH}
echo "TORCH_INDEX_URL=${TORCH_INDEX_URL}" >> ${ENV_FILE_PATH}

echo ".env file created at ${ENV_FILE_PATH}"
echo "   - Batch Size: ${BATCH_SIZE}"
echo "   - Memory Limit: ${MEMORY_LIMIT}"
echo "   - Swap Limit (Total): ${SWAP_LIMIT}"
echo "   - SHM Size: ${SHM_SIZE}"
echo "   - Train Args: ${TRAIN_ARGS}"

echo "🔧 Ensuring host log and data directories exist..."
mkdir -p "${SCRIPT_DIR}/intelligence/logs"
mkdir -p "${SCRIPT_DIR}/intelligence/data"
# Create bind-mount sources as the host user (Docker would create them as root).
mkdir -p "${SCRIPT_DIR}/client/data/level_saves"

# Execution
echo "📖 Using base image: ${BASE_IMAGE_VAR}"
echo "🚀 Starting the intelligence container..."

if [ -n "$BUILD_FLAG" ]; then
  echo "🛠️  Build flag detected. Forcing image rebuild."
fi

echo "🧹 Cleaning up old containers..."
docker compose --project-directory ${SCRIPT_DIR} ${COMPOSE_FILES} down
echo "🚀 docker compose up ${DETACH_FLAG:-(attached)} ${BUILD_FLAG}"
if [ -n "$ADAPT_MEMORY" ]; then
  # Outlives this script when detached; attached, it ends with the script.
  nohup "${SCRIPT_DIR}/docker/adapt-memory.sh" "${CONTAINER_NAME}" >/dev/null 2>&1 &
  watcher=$!
  [ -n "${DETACH_FLAG}" ] || trap 'kill "$watcher" 2>/dev/null || true' EXIT
fi
docker compose --project-directory ${SCRIPT_DIR} ${COMPOSE_FILES} up ${DETACH_FLAG} ${BUILD_FLAG} --remove-orphans
if [ -n "${DETACH_FLAG}" ]; then
  echo "🩺 Waiting for training server on :8001 ..."
  deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if curl -sf "http://localhost:8001/init" >/dev/null 2>&1; then
      echo "✅ Intelligence server healthy (GET /init)."
      docker compose --project-directory ${SCRIPT_DIR} ${COMPOSE_FILES} ps
      exit 0
    fi
    # Fail fast if the container died (e.g. OOM / compile error).
    status="$(docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}:{{.State.OOMKilled}}' "${CONTAINER_NAME}" 2>/dev/null || echo missing)"
    case "$status" in
      running:* ) ;;
      missing)
        echo "❌ Container missing while waiting for /init." >&2
        exit 1
        ;;
      *)
        echo "❌ Container left running state: ${status}" >&2
        docker compose --project-directory ${SCRIPT_DIR} ${COMPOSE_FILES} logs --tail 80 >&2 || true
        exit 1
        ;;
    esac
    sleep 2
  done
  echo "❌ Timed out waiting for GET /init." >&2
  docker compose --project-directory ${SCRIPT_DIR} ${COMPOSE_FILES} logs --tail 80 >&2 || true
  exit 1
fi
