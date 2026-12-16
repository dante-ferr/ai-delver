# AI Delver

**AI Delver** is a simulation framework where an AI agent learns to navigate 2D environments filled with obstacles, traps, and goals.

📖 **[Read the Documentation](https://dante-ferr.github.io/ai-delver/)**

This repo encapsulates all of its internal dependencies, serving as a development environment. So the purpose of working with it is to be able to change the codes of any of those dependencies, with those changes affecting the entire project's behavior in real time. Therefore, you must expect the tutorial sections below to work on a development standpoint, while the production environment should be set up separately on the client and intelligence projects (but this is not available yet. The production environment will only be available after the first beta version of Ai Delver).

## Quick start

```bash
git clone --recurse-submodules https://github.com/dante-ferr/ai-delver.git
cd ai-delver
make run        # or: ./run.sh
```

`make run` initializes missing submodules, installs the client into `client/.venv` (Python 3.13 via uv),
builds the runtime Rust extension, starts the intelligence backend in a detached Docker container,
waits until `GET http://localhost:8001/init` answers, and then opens the client GUI.
Closing the client (or Ctrl+C) stops and removes the backend container.
The first run is slow: it builds the Docker image and compiles the Rust trainer.

**Requirements:** Linux with a display, Docker + Docker Compose plugin, [uv](https://docs.astral.sh/uv/)
(or Poetry + Python 3.13), [Rust/cargo](https://rustup.rs), git, curl. A GPU is optional; it is used automatically when available, otherwise the backend runs on CPU.

**Defaults and overrides** (environment variables or `make` variables):

| Variable | Default | Meaning |
| --- | --- | --- |
| `AI_ARGS` | auto | Backend resources (also the default for `make run-ai-dev`): batch size from `intelligence/config.toml` (38); memory cap of the RAM free at launch minus 2 GB (4–16 GB), with swap and shm derived from it. Anything you do not pass is still sized automatically. Unless you pass `--memory`, the cap keeps following free RAM during training |
| `AI_GPU` | `auto` | Uses the GPU when an NVIDIA card and the NVIDIA Container Toolkit are present; `gpu` or `cpu` forces a mode |
| `AI_HEALTH_TIMEOUT` | `1800` | Seconds to wait for the backend |
| `CLIENT_ENTRY` | `editor` | `editor`, `game` or `ai` |
| `KEEP_BACKEND` | `0` | `1` leaves the backend running after the client exits |

Example: `make run AI_GPU=cpu AI_ARGS="--batch-size=24 --memory=13G --swap=16G --shm=4g"`

**Stopping:** close the client window or press Ctrl+C. If a backend was left running, `make stop`.

## Features

- 🧠 **AI Integration**: Reinforcement learning support for training agents to solve complex spatial challenges.
- 🧱 **Level Editor**: A GUI tool for designing levels using a tile-based system powered by Pytiling.
- 📊 **Replay System**: Save and review agent behaviors. Also see statistics regarding the AI's attempts.

## Modules

- `client`: Client-side of the project. It includes every piece of interface the user needs to interact with in order to play AI Delver.
- `intelligence`: Server-side of the project. It manages the AI processing with TensorFlow needed to train the delver.
- `level`: Includes the code for the level model and grid map serialization.
- `runtime`: Responsible for the simulation runtime, game loop, physics engine, and replay systems.
- `agent`: Wrapper for agent metadata, loading, and saving functionality.
- `assets`: Graphical and game resources.
- [`pytiling`](https://github.com/dante-ferr/pytiling.git) (Submodule): Autotiling library for handling tilemaps.
- [`pyglet-dragonbones`](https://github.com/dante-ferr/pyglet-dragonbones.git) (Submodule): Renderer for DragonBones animation assets in `pyglet`.

## Requirements

- pyenv
- python poetry
- A decent NVIDIA GPU is highly recommended. If you don't own one, tensorflow will only use your CPU's processing power, which is super slow. Additionaly you must have in your system:
  - NVIDIA Gpu Drivers
  - NVIDIA Container Toolkit
- docker
- docker-compose
- docker buildx

## Development (two terminals)

- Git clone Ai Delver (this repo) with its submodules: `git clone --recurse-submodules -j8 https://github.com/dante-ferr/ai-delver.git`
- Run `make build-client-dev` once to install the client.
- Run `make run-ai-dev` (backend in the foreground; add `ARGS="--cpu"` or `ARGS="--gpu"` to force a mode)
- Run `make run-client-dev` (on another terminal).

## Commands

- `make update-submodules`  
  Initializes and updates git submodules without overwriting local changes. It's automatically triggered on the next commands.

- `build-ai-dev`
  - Builds the intelligence container, enforces the application of changes on docker-related files and turns the container on.
  - Args:
    - --memory (default: 12G): The amount of RAM dedicated to the container. It's important to set a number compatible to your machine, otherwise your system may freeze.
    - --batch-size (default: 32): The amount of parallel environments per training session. Setting a low number will make training too slow, as will setting a very high number (which might even freeze your system as well).
    - --shm (default: 2g): Shared memory size. Essential to prevent Python multiprocessing crashes when using many parallel environments.
    - --swap (default: 14G): Total memory limit (RAM + Swap). Setting this protects your host OS from OOM locking if the training consumes too much memory.
    - Ex: make build-ai-dev ARGS="--batch-size=48 --memory=12G --shm=2g --swap=14G"

- `run-ai-dev`
  Starts the intelligence **training server** (`serve` on `localhost:8001`) in the foreground so logs stay attached; Ctrl+C stops the container.
  - Args: the same as `build-ai-dev`, plus optional `--train-args=…` to override the container command (default `serve --host 0.0.0.0 --port 8001`; use `train …` for one-shot jobs), and `--detach` to run in the background instead.

- `build-client-dev`
  Builds the client side by installing its dependencies.

- `run-client-dev`
  Executes the client-side application.

- `docs-serve`
  Launches a local development server for previewing the project documentation using `mdbook`. The docs will be available at `http://localhost:3000` and will auto-rebuild on file changes.

## Tweaks
You can tweak the ai training settings at intelligence/config.toml. Be careful, because some of them might break the app if changed.

## License

This project is licensed under the **PolyForm Noncommercial License 1.0.0**. Commercial use, commercial distribution, or monetized exploitation of this software is strictly prohibited. See the [LICENSE](file:///home/dante/Code/projects/ai-delver/LICENSE) file for details.