# hiApp HTTP API

English | [简体中文](./api.zh-CN.md)

The web page uses this API, and so can your own scripts. The running server also serves
an interactive OpenAPI page at `/api/docs` (FastAPI's Swagger UI).

## Contents

- [Conventions](#conventions)
- [Accounts](#accounts)
- [Robots and the session](#robots-and-the-session)
- [Motion controls](#motion-controls)
- [Commands](#commands)
- [Readings](#readings)
- [Live stream (WebSocket)](#live-stream-websocket)
- [Cameras](#cameras)
- [3D model](#3d-model)
- [Example](#example)

## Conventions

- Bodies and answers are JSON. Angles are in rad, angular rates in rad/s, speeds in m/s.
- **Joints go by name**, never by index: `{"left_elbow": 0.3}`. Arrays in answers
  (`joint_pos`, `target`, ...) follow the order of `joints` in `GET /api/session`.
  A reading the robot does not have is `null`.
- When accounts are on, every `/api/*` route except `GET /api/auth/me` and
  `POST /api/auth/{login,register,logout}` needs the `hiapp_session` cookie from a login.
  Without it the answer is 401 `{"detail", "code": "login_required", "args": {}}`.
  `/api/auth/users*` answers 403 (`"code": "admin_only"`) to a non-admin.
- Errors:

  | Status | When |
  |---|---|
  | 400 | Bad input: an unknown joint name, a bad mode, a motion control the robot does not have, a bad depth range, a bad username or a short password. |
  | 401 | Not logged in, or a wrong username or password. |
  | 403 | The command needs control (`"take control first"`), the robot is e-stopped (`"e-stopped: reset the robot first"`), the connection is read-only, the command does not fit the robot (a walk command to a robot without a walking controller, a joint target to a joint the controller drives), switching motion controls on a real robot, a wrong setup code, or the account is not approved. |
  | 404 | No such user, mesh or 3D model; a camera with no depth image; accounts are off. |
  | 409 | No robot connected (`"no robot connected"`); a sim model not installed (`"code": "model_missing"`); a username is taken; a mesh asked for under an old model key. |
  | 429 | Too many failed logins for this name. |
  | 500 | The robot refused or failed: the `detail` is the error's type and message, for example `"SafetyError: ..."` or `"RobotBusyError: ..."`. |
  | 501 | A camera stream without OpenCV installed. |

  Account errors and `model_missing` carry a stable `code` and its `args` besides `detail`.

## Accounts

| Route | Body | Answer |
|---|---|---|
| `GET /api/auth/me` | | `{"required": false, "user": null}` with accounts off; else `{"required": true, "user": USER or null, "first": true when no account exists}` |
| `POST /api/auth/register` | `{"name", "password", "setup_code"}` | `USER`. `setup_code` is needed for the first account only. |
| `POST /api/auth/login` | `{"name", "password"}` | `USER`, and sets the `hiapp_session` cookie |
| `POST /api/auth/logout` | | `{"ok": true}`, clears the cookie |
| `GET /api/auth/users` | | `[USER, ...]` (admins) |
| `POST /api/auth/users/{name}/approve` | | `USER` (admins) |
| `DELETE /api/auth/users/{name}` | | `{"ok": true}` (admins; not yourself) |

`USER` is `{"name", "admin", "approved", "created"}`, `created` in Unix seconds.

## Robots and the session

The server has at most one session: one connected robot.

| Route | Body | Answer |
|---|---|---|
| `GET /api/configs` | | `[CONFIG, ...]`, the robot picker. A config that does not load is `{"name", "error", "motion": []}`. |
| `GET /api/session` | | `{"connected": false}`, or `{"connected": true, ...SESSION}` |
| `POST /api/session` | `{"config", "mode": "sim" \| "view" \| "control", "overrides": {}}` | `{"connected": true, ...SESSION}`. Closes the current session first. In `sim` the session takes control at once. A `sim` config whose model file is missing answers 409 `{"detail", "code": "model_missing", "args": {"why"}}`, and the current session stays. |
| `DELETE /api/session` | | `{"connected": false}`. Releases control and disconnects. |

`CONFIG` is one picker card:

| Field | Meaning |
|---|---|
| `name`, `robot`, `kind` | Config name, robot name, `humanoid` / `arm` / ... |
| `dofs`, `floating_base` | Joint count; whether the base floats. |
| `cameras`, `end_effectors` | Names. |
| `layers` | The `type` of each layer in the config, `["wbc"]` for a whole-body controller. |
| `sim`, `sim_only`, `sim_why` | `sim`: "sim" mode runs MuJoCo (else the toy body, with the reason in `sim_why`). `sim_only`: a `*_mujoco` config, simulation only. |
| `missing` | Why the config cannot connect in `sim`: its model file is not installed, and how to put it in place. `""` when nothing is missing. |
| `motion` | The ids of its motion controls ([Motion controls](#motion-controls)). |

A motion control config (`g1_sonic`, `engineai_pm01_loco`, ...) is not a card of its own; it
is listed under its base robot's `motion`. `POST /api/session` takes it by name.

`SESSION` describes the robot:

| Field | Meaning |
|---|---|
| `config`, `config_name`, `mode`, `name`, `kind` | The config built, its picker name, connection mode, robot name, `humanoid` / `arm` / ... |
| `motion` | The motion control it runs: an id, `"none"` (joint control of a robot that has motion controls), or `null`. |
| `floating_base`, `simulated` | Booleans. |
| `sim_backend`, `sim_error` | In `sim`: `"mujoco"` or `"toy"`, and why it is not MuJoCo. |
| `control_hz` | The control loop's nominal rate. |
| `joints` | `[{"name", "limit": [low, high] or null}, ...]`, in the order of every joint array. |
| `parts` | Part tree: `{path: {"joints", "cameras", "end_effectors", "children"}}`; the root is `"(root)"`. |
| `cameras`, `cameras_with_frames` | Camera names; those that have given an image so far. |
| `depth_cameras`, `cameras_with_depth` | RGB-D cameras (configured with `depth: true`); those that have given a depth image so far. |
| `end_effectors` | Names. |
| `action_modes` | Control modes the robot accepts. |
| `skills` | `[{"name", "description", "parameters" (JSON Schema), "requires", "duration_s", ...}]` |
| `max_speed` | Joint speed limit for targets, rad/s (0.5). |
| `joint_control`, `walking` | `joint_control`: the robot takes joint position targets. `walking`: a whole-body controller drives it; send walk commands, not joint targets. |
| `direct_joints` | Under a whole-body controller, the joints it leaves free for `targets`. |
| `velocity_joints` | Joints driven by velocity (wheels) in joint control: `{name: slider limit in rad/s}`, `{}` for most robots. |
| `velocity_limits` | Walk limits `[[min, max] for vx, vy, wz]` (m/s, m/s, rad/s). |

`overrides` is passed to hiRobot's `make_robot(config, overrides=...)`, for example
`{"body": {"driver": {"network_interface": "eth0"}}}`. `view` ignores it.

## Motion controls

| Route | Body | Answer |
|---|---|---|
| `GET /api/motion` | | `{"base", "active", "options", "sibling", "switchable", "reason", "why"}` |
| `POST /api/motion` | `{"id"}` | `{"connected": true, ...SESSION}`. Reconnects the simulation with that option, from the start. |

- `base`: the robot config the options belong to, `null` when the robot has none.
- `active`: the option running now; `"none"` is joint control.
- `options`: `[{"id", "profile", "description", "joint_names", "free_joints", "velocity_limits",
  "missing_files", "model_missing"}, ...]`, first `"none"`, then each whole-body controller.
  `joint_names` are the joints it drives, `missing_files` the controller's files that are not
  in place, `model_missing` why the robot's model is not installed (`""` when it is).
- `sibling`: for a robot with no options, another config of the same robot that has some
  (the hung G1 points to `unitree_g1_mujoco_standing`).
- `switchable`: `false` on a real robot (`"reason": "real"`, `why` says so); `POST` then
  answers 403. An id that is not in `options` answers 400.

## Commands

All of these answer 409 without a session. `targets`, `velocity`, `joint_velocity`, `align`,
`hold` and `skills/{name}` also need control and no e-stop, and answer 403 otherwise. On a
read-only (`view`) connection, `claim` and `reset` answer 403.

| Route | Body | Answer | What it does |
|---|---|---|---|
| `POST /api/claim` | | `{"control": true}` | Take the command lease (named `hiapp`) and set the targets to the measured pose. |
| `POST /api/release` | | `{"control": false}` | Hold, then give the lease back. |
| `POST /api/targets` | `{"targets": {"joint": rad, ...}}` | `{"ok": true}` | Change the targets of the joints given; the others keep theirs. The control loop moves toward them at `max_speed` at most. Under a whole-body controller, only `direct_joints`. |
| `POST /api/velocity` | `{"velocity": [vx, vy, wz]}` | `{"ok": true}` | Walk a `walking` robot (body frame, m/s, m/s, rad/s), clipped to `velocity_limits`. Lasts 0.3 s: repeat it while walking. All zeros stands the robot at once. |
| `POST /api/joint_velocity` | `{"velocities": {"joint": rad/s, ...}}` | `{"ok": true}` | Spin `velocity_joints` (wheels), clipped to their limits; the others keep theirs. Lasts 0.3 s like a walk command, then the joint goes back to 0. Not while a walking controller drives the wheels. |
| `POST /api/align` | | `{"ok": true}` | Targets := measured pose. |
| `POST /api/hold` | | `{"ok": true}` | `hold()` through the lease; the held pose becomes the target. |
| `POST /api/reset` | | `{"ok": true}` | Clear an e-stop and reset the robot (takes control if needed). |
| `POST /api/estop` | | `{"estopped": true}` | The robot's `estop()`, at once. Needs no control. |
| `POST /api/skills/{name}` | `{"args": {...}}` | `{"result": ...}` | Run a robot skill and wait for it (120 s at most). |
| `DELETE /api/skills` | | `{"ok": true}` | Stop the running skill. |

Targets are position targets. hiApp sends them from its control loop, at the robot's
`control_hz`, through the lease, hiRobot's arbiter and safety gate, then the driver.

## Readings

| Route | Answer |
|---|---|
| `GET /api/status` | The robot's health and the alerts, from a cache the control loop refreshes every second: `battery`, `max_joint_temperature`, `joint_temperature` (by joint name), `board_temperature`, `joint_faults`, `fault`, `audit`, `safety`, `command`, `extra` (vendor status fields), `skill_running`, `sources`, `limits`, `alerts`. A field the robot does not report is `null` or empty. |
| `GET /api/events?since=N` | Command events from index `N` on: `[{"t", "kind", "lease", "priority", "call", "detail", "parts"}, ...]` |

Each alert is `{"level": "red" | "yellow", "key", "section", "text", "args"}`; red ones
come first.

## Live stream (WebSocket)

`WS /api/stream` pushes JSON messages, 20 a second:

- `{"type": "idle"}` when no robot is connected.
- `{"type": "obs", ...}`: the latest observation. `t`, `loop_hz`, `control_hz`, `obs_age`
  (seconds), `sources` (`{name: {"age", "seq"}}`), `control`, `lease_note`, `estopped`,
  `error`, `target`, `sent`, `velocity` (the walk command in force, or `null`), `joint_pos`,
  `joint_vel`, `joint_torque`, `base_rpy`, `base_position`, `gripper`, `ee_poses`, `cameras`,
  `depth` (cameras with a depth image), and `extra`: the robot's readings from
  `Observation.extra`, numbers or arrays of at most 16 numbers, such as Mondo Beni's
  `head_angular_velocity`. A robot with `velocity_joints` also gets `joint_velocity_cmd`
  (`{name: rad/s}`, 0 when idle).
- Once a second, also `{"type": "status", ...}`: the same fields as `GET /api/status`,
  plus `events`, the command events since the last status message.

With accounts on, the handshake needs the login cookie. The server checks it again every
second and closes with code 4401 after a logout or when the account is removed. When the
socket closes while it holds control of a real robot, hiApp releases control and the robot
holds.

## Cameras

Each stream needs OpenCV (`hiapp[camera]`; 501 without it) and is MJPEG
(`multipart/x-mixed-replace`), at most 640 px wide, about 15 frames a second.

| Route | Answer |
|---|---|
| `GET /api/cameras/{name}.mjpg` | The camera's colour images. 204 when it has not given an image in this session. |
| `GET /api/cameras/{name}/depth.mjpg?near=0.2&far=5` | The camera's depth in false colour: `near` m and nearer blue, `far` m and farther red, no reading black. 204 when it has not given a depth image; 400 unless `0 <= near < far <= 65`. |
| `GET /api/cameras/{name}/depth` | The latest depth image's `{"min", "max", "valid", "near", "far"}`: nearest and farthest reading (m), the share of pixels with a reading, and the colour scale's default ends. 404 for a camera with no depth image. |

## 3D model

Read-only: these draw the robot and never command it.

| Route | Answer |
|---|---|
| `GET /api/model` | `{"available": true, "bodies", "geoms", "meshes", "key", "unmatched_joints"}`, or `{"available": false, "reason", "detail"}` when the robot has no model to draw. |
| `GET /api/model/mesh/{i}?k=KEY` | Mesh `i`: little-endian `u4` vertex count, `u4` face count, float32 vertices, uint32 faces. gzip when asked. 409 when `KEY` is not the current model's. |
| `GET /api/model/pose` | `{"key", "t", "pose"}`: one `[x, y, z, qw, qx, qy, qz]` row per body, from the latest observation. |

## Example

Connect the MuJoCo G1 (in `sim` the session takes control at once), bend the left elbow,
then release control and disconnect:

```bash
B=http://127.0.0.1:8600
curl -s -X POST $B/api/session -H 'content-type: application/json' \
     -d '{"config": "unitree_g1_mujoco", "mode": "sim"}' > /dev/null
curl -s -X POST $B/api/targets -H 'content-type: application/json' \
     -d '{"targets": {"left_elbow": 0.5}}'          # {"ok":true}
sleep 2                                             # 0.5 rad at 0.5 rad/s: 1 s
curl -s -X POST $B/api/release                      # {"control":false}
curl -s -X DELETE $B/api/session                    # {"connected":false}
```

To walk a robot from a script, see
[`examples/walk_over_http.py`](../examples/walk_over_http.py): it connects Mondo Beni in
MuJoCo, switches it to its walking controller (`POST /api/motion`), sends
`POST /api/velocity` every 0.1 s, then stands it and disconnects. It needs `hiapp[wbc]` and
the controller's files.

With accounts on, log in first and send the cookie:

```bash
curl -s -c cookies.txt -X POST $B/api/auth/login -H 'content-type: application/json' \
     -d '{"name": "alice", "password": "..."}'
curl -s -b cookies.txt $B/api/session
```
