# hiApp HTTP 接口

[English](./api.md) | 简体中文

网页用的就是这套接口，你自己的脚本也能用。运行中的服务还在 `/api/docs` 提供一个可交互的 OpenAPI 页面
（FastAPI 的 Swagger UI）。

## 目录

- [约定](#约定)
- [账号](#账号)
- [机器人和会话](#机器人和会话)
- [运控](#运控)
- [命令](#命令)
- [读数](#读数)
- [实时推送（WebSocket）](#实时推送websocket)
- [相机](#相机)
- [3D 模型](#3d-模型)
- [示例](#示例)

## 约定

- 请求体和回复都是 JSON。角度单位 rad，角速度 rad/s，速度 m/s。
- **关节按名字传**，不按下标：`{"left_elbow": 0.3}`。回复里的数组（`joint_pos`、`target`……）按
  `GET /api/session` 里 `joints` 的顺序。机器人没有的读数是 `null`。
- 开了账号时，除了 `GET /api/auth/me` 和 `POST /api/auth/{login,register,logout}`，所有 `/api/*` 都要登录得到的
  `hiapp_session` cookie。没有时回 401 `{"detail", "code": "login_required", "args": {}}`。
  非管理员访问 `/api/auth/users*` 回 403（`"code": "admin_only"`）。
- 错误：

  | 状态码 | 什么时候 |
  |---|---|
  | 400 | 输入不对：未知关节名、错误的连接方式、机器人没有的运控、错误的深度范围、不合规的用户名、太短的密码。 |
  | 401 | 没登录，或用户名、密码错。 |
  | 403 | 命令要先获取控制（`"take control first"`）、机器人已急停（`"e-stopped: reset the robot first"`）、只读连接、命令和机器人对不上（给没有走路控制器的机器人发走路命令，给控制器驱动的关节发目标）、在真机上切换运控、初始化码错，或账号还没被批准。 |
  | 404 | 没有这个用户、网格或 3D 模型；相机没有深度图；没开账号。 |
  | 409 | 没连机器人（`"no robot connected"`）；仿真模型未安装（`"code": "model_missing"`）；用户名已被占用；用旧的模型 key 取网格。 |
  | 429 | 这个用户名登录失败次数太多。 |
  | 500 | 机器人拒绝或出错：`detail` 是错误类型和消息，比如 `"SafetyError: ..."` 或 `"RobotBusyError: ..."`。 |
  | 501 | 没装 OpenCV 时请求相机流。 |

  账号相关的错误和 `model_missing` 除了 `detail` 还带固定的 `code` 和对应的 `args`。

## 账号

| 路由 | 请求体 | 回复 |
|---|---|---|
| `GET /api/auth/me` | | 没开账号时 `{"required": false, "user": null}`；开了时 `{"required": true, "user": USER 或 null, "first": 还没有任何账号时为 true}` |
| `POST /api/auth/register` | `{"name", "password", "setup_code"}` | `USER`。只有第一个账号要 `setup_code`。 |
| `POST /api/auth/login` | `{"name", "password"}` | `USER`，并设 `hiapp_session` cookie |
| `POST /api/auth/logout` | | `{"ok": true}`，清掉 cookie |
| `GET /api/auth/users` | | `[USER, ...]`（管理员） |
| `POST /api/auth/users/{name}/approve` | | `USER`（管理员） |
| `DELETE /api/auth/users/{name}` | | `{"ok": true}`（管理员；不能删自己） |

`USER` 是 `{"name", "admin", "approved", "created"}`，`created` 是 Unix 秒。

## 机器人和会话

服务端最多一个会话，也就是一台连着的机器人。

| 路由 | 请求体 | 回复 |
|---|---|---|
| `GET /api/configs` | | `[CONFIG, ...]`，即机器人选择页。加载不了的配置是 `{"name", "error", "motion": []}`。 |
| `GET /api/session` | | `{"connected": false}`，或 `{"connected": true, ...SESSION}` |
| `POST /api/session` | `{"config", "mode": "sim" \| "view" \| "control", "overrides": {}}` | `{"connected": true, ...SESSION}`。先关掉当前会话。`sim` 下会话一连上就获取控制。`sim` 配置缺模型文件时回 409 `{"detail", "code": "model_missing", "args": {"why"}}`，当前会话保留。 |
| `DELETE /api/session` | | `{"connected": false}`。放开控制并断开。 |

`CONFIG` 是一张选择页卡片：

| 字段 | 含义 |
|---|---|
| `name`、`robot`、`kind` | 配置名、机器人名、`humanoid` / `arm` / …… |
| `dofs`、`floating_base` | 关节数；是否浮动基座。 |
| `cameras`、`end_effectors` | 名字列表。 |
| `layers` | 配置里每个 layer 的 `type`，全身控制器是 `["wbc"]`。 |
| `sim`、`sim_only`、`sim_why` | `sim`："仿真"方式跑 MuJoCo（否则跑 toy 本体，原因在 `sim_why`）。`sim_only`：`*_mujoco` 配置，只能仿真。 |
| `missing` | 这个配置在 `sim` 下为什么连不上：模型文件没装，以及怎么放好。什么都不缺时是 `""`。 |
| `motion` | 它的运控 id（见[运控](#运控)）。 |

运控配置（`g1_sonic`、`engineai_pm01_loco`……）不单独成卡片，列在它的基础机器人的 `motion` 里。`POST /api/session`
按名字也能连它。

`SESSION` 描述机器人：

| 字段 | 含义 |
|---|---|
| `config`、`config_name`、`mode`、`name`、`kind` | 实际建的配置、选择页里的名字、连接方式、机器人名、`humanoid` / `arm` / …… |
| `motion` | 正在跑的运控：一个 id；`"none"`（有运控的机器人在关节控制下）；或 `null`。 |
| `floating_base`、`simulated` | 布尔值。 |
| `sim_backend`、`sim_error` | `sim` 下：`"mujoco"` 或 `"toy"`，以及为什么不是 MuJoCo。 |
| `control_hz` | 控制循环的额定频率。 |
| `joints` | `[{"name", "limit": [下限, 上限] 或 null}, ...]`，所有关节数组都按这个顺序。 |
| `parts` | 部件树：`{路径: {"joints", "cameras", "end_effectors", "children"}}`；根是 `"(root)"`。 |
| `cameras`、`cameras_with_frames` | 相机名；到目前为止出过画面的相机。 |
| `depth_cameras`、`cameras_with_depth` | RGB-D 相机（配置里 `depth: true`）；到目前为止出过深度图的相机。 |
| `end_effectors` | 名字列表。 |
| `action_modes` | 机器人接受的控制模式。 |
| `skills` | `[{"name", "description", "parameters"（JSON Schema）, "requires", "duration_s", ...}]` |
| `max_speed` | 目标的关节速度上限，rad/s（0.5）。 |
| `joint_control`、`walking` | `joint_control`：机器人接受关节位置目标。`walking`：全身控制器驱动它，要发走路命令，不发关节目标。 |
| `direct_joints` | 有全身控制器时，它留给 `targets` 的空闲关节。 |
| `velocity_joints` | 关节控制下按速度驱动的关节（轮子）：`{名字: 滑条上限 rad/s}`，大多数机器人是 `{}`。 |
| `velocity_limits` | 走路速度范围 `[[min, max]，依次为 vx、vy、wz]`（m/s、m/s、rad/s）。 |

`overrides` 原样传给 hiRobot 的 `make_robot(config, overrides=...)`，比如
`{"body": {"driver": {"network_interface": "eth0"}}}`。`view` 不用它。

## 运控

| 路由 | 请求体 | 回复 |
|---|---|---|
| `GET /api/motion` | | `{"base", "active", "options", "sibling", "switchable", "reason", "why"}` |
| `POST /api/motion` | `{"id"}` | `{"connected": true, ...SESSION}`。用那个选项重新连接仿真，从头开始。 |

- `base`：这些选项所属的机器人配置，机器人没有运控时是 `null`。
- `active`：现在跑的选项；`"none"` 是关节控制。
- `options`：`[{"id", "profile", "description", "joint_names", "free_joints", "velocity_limits",
  "missing_files", "model_missing"}, ...]`，第一个是 `"none"`，后面是各个全身控制器。`joint_names` 是它驱动的关节，
  `missing_files` 是控制器缺的文件，`model_missing` 是机器人模型为什么没装（装了是 `""`）。
- `sibling`：没有选项的机器人，同一台机器人另一个有选项的配置（吊着的 G1 指向 `unitree_g1_mujoco_standing`）。
- `switchable`：真机上是 `false`（`"reason": "real"`，`why` 说明原因），这时 `POST` 回 403。不在 `options` 里的 id 回 400。

## 命令

没有会话时都回 409。`targets`、`velocity`、`joint_velocity`、`align`、`hold` 和 `skills/{name}` 还要已获取控制、
没急停，否则回 403。只读（`view`）连接上 `claim` 和 `reset` 回 403。

| 路由 | 请求体 | 回复 | 做什么 |
|---|---|---|---|
| `POST /api/claim` | | `{"control": true}` | 获取命令租约（名字是 `hiapp`），把目标设成实测姿态。 |
| `POST /api/release` | | `{"control": false}` | 先保持，再交还租约。 |
| `POST /api/targets` | `{"targets": {"关节": rad, ...}}` | `{"ok": true}` | 改给出的关节的目标，其余不变。控制循环以最多 `max_speed` 的速度向目标靠近。有全身控制器时只能给 `direct_joints`。 |
| `POST /api/velocity` | `{"velocity": [vx, vy, wz]}` | `{"ok": true}` | 让 `walking` 的机器人走（机体坐标系，m/s、m/s、rad/s），超出 `velocity_limits` 的截断。管 0.3 秒：走的时候要一直重复发。全 0 马上站住。 |
| `POST /api/joint_velocity` | `{"velocities": {"关节": rad/s, ...}}` | `{"ok": true}` | 让 `velocity_joints`（轮子）转，超出上限的截断，其余不变。和走路命令一样管 0.3 秒，之后回 0。走路控制器驱动轮子时不能用。 |
| `POST /api/align` | | `{"ok": true}` | 目标 := 实测姿态。 |
| `POST /api/hold` | | `{"ok": true}` | 经租约调用 `hold()`；保持的姿态成为目标。 |
| `POST /api/reset` | | `{"ok": true}` | 清除急停并复位机器人（需要时自动获取控制）。 |
| `POST /api/estop` | | `{"estopped": true}` | 马上调用机器人的 `estop()`。不需要控制。 |
| `POST /api/skills/{name}` | `{"args": {...}}` | `{"result": ...}` | 运行一个机器人技能并等它结束（最多 120 秒）。 |
| `DELETE /api/skills` | | `{"ok": true}` | 停下正在运行的技能。 |

目标是位置目标。hiApp 从自己的控制循环里按机器人的 `control_hz` 发出，经过租约、hiRobot 的仲裁器和安全门，再到驱动。

## 读数

| 路由 | 回复 |
|---|---|
| `GET /api/status` | 机器人的健康读数和告警，来自控制循环每秒刷新一次的缓存：`battery`、`max_joint_temperature`、`joint_temperature`（按关节名）、`board_temperature`、`joint_faults`、`fault`、`audit`、`safety`、`command`、`extra`（厂商状态字段）、`skill_running`、`sources`、`limits`、`alerts`。机器人不报告的字段是 `null` 或空。 |
| `GET /api/events?since=N` | 从第 `N` 条起的命令事件：`[{"t", "kind", "lease", "priority", "call", "detail", "parts"}, ...]` |

每条告警是 `{"level": "red" | "yellow", "key", "section", "text", "args"}`，红色在前。

## 实时推送（WebSocket）

`WS /api/stream` 每秒推 20 条 JSON 消息：

- 没连机器人时是 `{"type": "idle"}`。
- `{"type": "obs", ...}`：最新的观测。`t`、`loop_hz`、`control_hz`、`obs_age`（秒）、`sources`
  （`{名字: {"age", "seq"}}`）、`control`、`lease_note`、`estopped`、`error`、`target`、`sent`、`velocity`
  （生效中的走路命令，或 `null`）、`joint_pos`、`joint_vel`、`joint_torque`、`base_rpy`、`base_position`、`gripper`、
  `ee_poses`、`cameras`、`depth`（有深度图的相机），以及 `extra`：机器人 `Observation.extra` 里的读数，数字或最多
  16 个数的数组，比如 Mondo Beni 的 `head_angular_velocity`。有 `velocity_joints` 的机器人还有 `joint_velocity_cmd`
  （`{名字: rad/s}`，不转时为 0）。
- 每秒还有一条 `{"type": "status", ...}`：字段和 `GET /api/status` 一样，另加 `events`，即上一条 status 以来的命令事件。

开了账号时，握手要带登录 cookie。服务端每秒再查一次，退出登录或账号被删后以 4401 关闭连接。
连接断开时如果它正控制着真机，hiApp 放开控制，机器人保持姿态。

## 相机

每个流都要 OpenCV（`hiapp[camera]`，没有时回 501），格式是 MJPEG（`multipart/x-mixed-replace`），最宽 640 像素，
每秒约 15 帧。

| 路由 | 回复 |
|---|---|
| `GET /api/cameras/{name}.mjpg` | 相机的彩色画面。本次会话里还没出过画面时回 204。 |
| `GET /api/cameras/{name}/depth.mjpg?near=0.2&far=5` | 相机的深度图，伪彩色：`near` 米及更近是蓝色，`far` 米及更远是红色，没有读数是黑色。没出过深度图时回 204；不满足 `0 <= near < far <= 65` 时回 400。 |
| `GET /api/cameras/{name}/depth` | 最新深度图的 `{"min", "max", "valid", "near", "far"}`：最近和最远的读数（米）、有读数的像素占比，以及色标的默认两端。没有深度图的相机回 404。 |

## 3D 模型

只读：这些只用来画机器人，从不命令它。

| 路由 | 回复 |
|---|---|
| `GET /api/model` | `{"available": true, "bodies", "geoms", "meshes", "key", "unmatched_joints"}`；机器人没有可画的模型时是 `{"available": false, "reason", "detail"}`。 |
| `GET /api/model/mesh/{i}?k=KEY` | 第 `i` 个网格：小端 `u4` 顶点数、`u4` 面数、float32 顶点、uint32 面。请求时可 gzip。`KEY` 不是当前模型的时回 409。 |
| `GET /api/model/pose` | `{"key", "t", "pose"}`：按最新观测，每个刚体一行 `[x, y, z, qw, qx, qy, qz]`。 |

## 示例

连上 MuJoCo 里的 G1（`sim` 下会话一连上就获取控制），弯一下左肘，然后放开控制并断开：

```bash
B=http://127.0.0.1:8600
curl -s -X POST $B/api/session -H 'content-type: application/json' \
     -d '{"config": "unitree_g1_mujoco", "mode": "sim"}' > /dev/null
curl -s -X POST $B/api/targets -H 'content-type: application/json' \
     -d '{"targets": {"left_elbow": 0.5}}'          # {"ok":true}
sleep 2                                             # 0.5 rad，0.5 rad/s：1 秒
curl -s -X POST $B/api/release                      # {"control":false}
curl -s -X DELETE $B/api/session                    # {"connected":false}
```

用脚本让机器人走路，见 [`examples/walk_over_http.py`](../examples/walk_over_http.py)：
它连上 MuJoCo 里的 Mondo Beni，切到走路控制器（`POST /api/motion`），每 0.1 秒发一次
`POST /api/velocity`，最后让它站住并断开。要装 `hiapp[wbc]`，控制器的文件也要放好。

开了账号时，先登录，再带上 cookie：

```bash
curl -s -c cookies.txt -X POST $B/api/auth/login -H 'content-type: application/json' \
     -d '{"name": "alice", "password": "..."}'
curl -s -b cookies.txt $B/api/session
```
