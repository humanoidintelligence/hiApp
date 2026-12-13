# Contributing to hiApp

hiApp is the browser app of the hi stack: a FastAPI server that drives one
hiRobot `Robot` session, and a plain HTML / CSS / JS front end. This page says
how to set up, what a change has to respect, and how to send it.

## Set up

```bash
git clone https://github.com/humanoidintelligence/hiApp.git && cd hiApp
# hiRobot is not on PyPI yet: install it from its repository first
pip install "hirobot[sim,camera] @ git+https://github.com/humanoidintelligence/hiRobot@v0.0.15"
pip install -e '.[camera,dev]'
python -m pytest                 # run from the repo root; uses hiRobot's toy and MuJoCo robots
ruff check .                     # what CI enforces (rules in pyproject.toml)
hiapp --config unitree_g1_mujoco # try the app in a browser
```

The tests need no real robot. CI (`.github/workflows/ci.yml`) runs ruff and the
tests on Python 3.10 and 3.12, with the hiRobot version that `pyproject.toml`'s
lower bound was tested with.

## Rules for a change

- **Only hiRobot's public API**: `make_robot`, the `Robot` contract, `claim`,
  `hirobot.sim.view.open_read_only`. No `_`-prefixed methods, and no path around
  the command lease (arbiter) or the safety gate. A feature hiRobot does not
  offer yet is a hiRobot issue first.
- **One thread talks to the robot.** All robot calls except `estop()` run on the
  session's control thread, because a simulator's renderer belongs to the thread
  that made it. HTTP handlers set targets or hand a call to
  `Session.run_on_loop`.
- **Joints travel by name** in the API (`{"left_elbow": 0.3}`), never by index.
- **Localhost by default.** Listening on any other host, or `--login`, requires
  a logged-in account (`src/hiapp/auth.py`). Don't add an endpoint under
  `/api/` that skips the login check unless it has to work before login.
- The front end has no build step: plain ES modules in `src/hiapp/web/`, shipped
  in the wheel. Don't add Node tooling.

## Working on real robots

hiApp moves real robots: the control switch, the joint sliders and skills send
commands to the hardware. Try every change in simulation first. On hardware,
start read-only (`--mode view`), then with the robot hung on a gantry at low
gains, an e-stop within reach and nobody inside its reach. A pull request that
changes what reaches the robot (targets, rate limits, the lease, e-stop or
release on disconnect) must say how it was checked, in simulation and on which
robot. Don't put real robot IP addresses, account files or setup codes in a
pull request.

## Pull requests

- One topic per pull request. Keep refactors separate from behavior changes.
- CI passes. Beyond the rules CI enforces, add no new `ruff check` findings in
  the files you touched.
- Update the docs your change makes wrong: the README, the pages in `docs/` and
  `examples/`, English and Chinese (`*.zh-CN.md`) together.
- Commit messages: a short summary line, then what changed and why.
- `.github/CODEOWNERS` assigns reviewers by path; `auth.py` and `server.py` are
  security-sensitive and have their own owners.

## Reporting problems

Open a GitHub issue with the robot config (`--config`), the connection mode
(simulation, read-only or control), the browser and device, the hiApp and
hiRobot versions, and the server log. For a hardware problem, say what the
robot did.

## License

hiApp is licensed under [Apache-2.0](LICENSE). By contributing you agree that
your contribution is licensed under the same terms.
