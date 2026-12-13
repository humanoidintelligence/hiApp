# hiApp: An App for hi-Series Agentic Robot Software Stacks

**English** | [简体中文](./index.zh-CN.md) · [GitHub](https://github.com/humanoidintelligence/hiApp) · [Changelog](../CHANGELOG.md)

hiApp is a web app for the end users of the hi stack. Pick a robot, see its joints, base,
cameras and health, move it with sliders, walk it, run its built-in skills, and stop it, all
from a browser and without writing code. It drives a
[hiRobot](https://github.com/humanoidintelligence/hiRobot) `Robot`, in simulation or on real
hardware; every command goes through hiRobot's command lease and safety gate.

<picture><source media="(prefers-color-scheme: dark)" srcset="../assets/overview-en-dark.png"><img src="../assets/overview-en-light.png" alt="hiApp home page on a simulated Unitree G1: 3D model, base attitude and joint sliders, head camera"></picture>

> [!WARNING]
> **Status: early draft.** The interface may change.
>
> **Safety on real robots.** A robot under software control can injure people and damage
> itself. Try everything in simulation first. On hardware, start read-only, then with the
> robot hung on a gantry at low gains, an e-stop within reach and nobody inside its reach.

## Quick start

```bash
pip install "hirobot[sim,assets] @ git+https://github.com/humanoidintelligence/hiRobot@v0.0.15"
git clone https://github.com/humanoidintelligence/hiApp.git && cd hiApp
pip install -e '.[camera]'
hirobot assets fetch --all             # the robots' body models, once
hiapp                                  # opens the robot picker in a browser
hiapp --config unitree_g1_mujoco       # connects to a MuJoCo G1 at start
```

[Install](install.md) has each step, walking robots and computers without a display.

## Pages

| Page | What is in it |
| --- | --- |
| [Install](install.md) | From a fresh clone to a simulated robot in the browser |
| [Pages](features.md) | What each page of the app shows and does |
| [Configuration](config.md) | Flags, environment variables, connection modes, accounts, phone and tunnel access |
| [HTTP API](api.md) | The API the page uses, for your own scripts |
