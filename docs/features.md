# hiApp pages

English | [简体中文](./features.zh-CN.md)

What each page of hiApp shows and what it lets you do. Every page except the robot picker
needs a connected robot. Flags named here are described in [config.md](config.md).

<picture><source media="(prefers-color-scheme: dark)" srcset="../assets/overview-en-dark.png"><img src="../assets/overview-en-light.png" alt="hiApp home page on a simulated Unitree G1"></picture>

## Contents

- [Layout](#layout)
- [Top bar](#top-bar)
- [Robot picker](#robot-picker)
- [Home](#home)
- [Joint sliders](#joint-sliders)
- [Info](#info)
- [Motion](#motion)
- [Cameras](#cameras)
- [Skills](#skills)
- [Log](#log)
- [Login and Users](#login-and-users)
- [On a phone](#on-a-phone)
- [Commands always pass hiRobot's checks](#commands-always-pass-hirobots-checks)

## Layout

- **Top bar**: the robot, the control switch, health chips, account, language, theme and
  e-stop.
- **Side bar**: an icon rail with Home, Info, Motion (robots with motion controls only),
  Skills and Log. It shows once a robot is connected.
- **Status bar** at the bottom: connection, control loop rate, observation delay, alert
  count (click it to open Info) and the last error. When the browser has had no message from
  the server for 1 s it shows how long the data has been stopped.

Each page has its own address (`#overview`, `#info`, `#motion`, ...), so a bookmark, an edit
after `#` in the address bar, or `--page` opens it directly. The Cameras (`#cameras`) and
Joints (`#joints`) pages have no side-bar item; their content is on the home page.

## Top bar

- **Robot name** with a coloured tag for the connection mode: Sim, Real · read-only, or
  Real · control. Without a robot it opens the picker. With one it opens a menu: "Switch
  robot", "Reset" and "Disconnect". Reset and disconnecting a real robot ask first; on
  disconnect hiApp releases control and the robot holds its pose.
- **Control switch.** Shows who commands the robot: "No control", "Web has control" or
  "Control taken over" (another program took the command lease). Click it to take or
  release control. On a real robot, taking control asks for a confirmation first. A
  read-only connection does not show it.
- **Health chips**: battery, highest joint temperature and the robot's state, as far as the
  robot reports them.
- **Account ▾** (when accounts are on): "Users" (admins) and "Log out".
- **Language** (EN / 中) and **theme** (light / dark) buttons.
- **E-stop**, at the right on every page; the Space key does the same while a robot is
  connected. It calls the robot's `estop()` at once, outside the control loop. The page
  then turns red and refuses every command until you click "Reset".

## Robot picker

One card per robot config: its name, type (humanoid or arm), joint, camera and end-effector
counts. A card shows "Whole-body" for a robot run by a whole-body controller, and "Motion ×N"
when the robot has N motion controls to pick on the Motion page. Search by name, id or type,
or filter by type.

A sim config whose model file is not on this machine is marked **Model not installed**; its
card says how to put the file in place, and it cannot connect until then
([install.md](install.md#4-robots-in-mujoco)).

Clicking a card opens the connect dialog. Pick the mode:

- **Sim**: simulated on this computer, safe to try anything. A `*_mujoco` config is
  simulation only; the dialog says which config opens the real robot.
- **Real · read-only**: watch a real robot; no command is sent.
- **Real · control**: commands move the real robot.

For the two real modes, enter the robot's network interface (for example `eth0`). The
dialog remembers the last mode and interface for each config in the browser.

## Home

- **Stage**: one source fills the page, the **3D model** of the robot (drag to orbit, scroll
  to zoom, "Reset view" at the end of its caption) or a camera. The 3D model is drawn from
  hiApp's own copy of the robot's model and never touches the robot. A robot without a model
  shows the reason instead.
- **Thumbnails** at the top right: every camera, an RGB-D camera's depth view after its
  colour view, and the 3D model. Click one to put it on the stage.
- **Card on the left**: the base attitude (roll, pitch and yaw, with an artificial horizon;
  a fixed-base robot shows "Fixed base") and the [joint sliders](#joint-sliders), scrolling
  inside the card.
- **Walk pad** at the bottom right, on a robot run by a walking controller: W/S forward and
  back, A/D sideways, Q/E turn, or the arrow buttons, with a speed slider. The page repeats the
  command while a key is held; letting go stands the robot. Speeds stay within what the
  controller was tested at: a direction it does not walk is greyed out, and a robot that needs
  a minimum speed to step (EngineAI PM01 forward, 0.4 m/s) gets at least that while a key is
  held.
- **Hold** keeps the current pose (needs control). **Reset**, in the robot menu, clears an
  e-stop and moves the robot back to its initial pose.

## Joint sliders

The joints grouped by limb: click a group's name to open it. Each row shows the name, the
measured position within the joint's limits, and the velocity. Click a row to plot its
measured position and target in the live chart; the filter box hides joints whose name does
not match.

With control, each joint has a slider that sets its **target**. hiApp's control loop moves
the command toward the target at 0.5 rad/s at most, so however fast you drag, the robot
follows slowly. Joints whose driver gives no limits use ±π and say so. Without control the
sliders are greyed out; on a read-only connection only the measured values show. Under a
whole-body controller only the joints it leaves free have sliders.

- **Align to current pose** sets every target to the measured position.
- **Zero** sets every target to 0 (clamped to the joint's limits); on a real robot it asks
  first.
- **Wheel speed sliders.** A joint driven by velocity (Mondo Beni's wheels) has a speed slider
  in rad/s instead, ±10 by default. The wheel spins while you hold the slider and stops when
  you let go or close the page. It is offered in joint control only, not while a walking
  controller drives the wheels. Without a balance controller Beni tips over soon after its
  wheels turn, so on the ground this only shows that the wheels respond.

## Info

The robot's facts and live health, refreshed once a second.

- **Robot**: config, type, control rate, action modes, end effectors, driver (sim or real).
- **Alerts**: one green "OK" line, or the alerts, red first. Clicking one scrolls to its
  section.
- **Link**: browser to server, control loop rate, observation delay, and each data source's
  delay, rate and reading number.
- **Health**: battery, joint temperatures (hottest first), board temperatures, joint faults.
- **Safety and control**: e-stop, robot fault, command lease holders, the safety gate's
  counts, the simulation pre-check, the current command and skill.
- **Robot readings**: the numbers the robot reports with each observation besides the common
  fields, such as Mondo Beni's head gyro (`head_angular_velocity`). Robots that report none
  don't show it.
- **Vendor raw data**: what the driver's status reports beyond the common fields, folded.

Fields a robot does not report say "Not reported by this robot" and raise no alert. The
thresholds: joint and board temperature 60 °C yellow, 70 °C red; battery 20 % yellow, 10 % red;
control loop below 80 % of its nominal rate yellow, below 50 % red; a data source older than 3
nominal periods yellow, unchanged for 1 s red.

## Motion

Shown for a robot with motion controls, which needs `hiapp[wbc]`
([install.md](install.md#5-walking-robots-optional)). One card per option: "None (joint
control)", a slider for every joint, and each whole-body controller (Unitree G1: SONIC and
Unitree Loco; Mondo Beni, EngineAI PM01 and T800, RoboParty RPO and RP1: their Loco). A card
shows which joints the controller drives, the free joints, the speed limits, whether its model
files are complete, and **Model not installed** when the robot's model is missing.

**Switch to this** reconnects the simulation with that controller, from the start. Switching
works in simulation only; on a real robot the buttons are disabled. The hung G1
(`unitree_g1_mujoco`) cannot walk; its page offers the free-standing one.

## Cameras

One tile per camera, streamed as MJPEG (at most 640 px wide, about 15 frames a second).
Click a tile to enlarge it. An RGB-D camera (the MuJoCo Unitree G1's head camera) shows its
depth image next to the colour image, in false colour from 0.2 m (blue) to 5 m (red), with
the nearest and farthest reading; pixels with no reading are black. The 3D model view is
shown here too.

## Skills

The skills the robot's own controller runs (walking, gestures and so on), as hiRobot's
`list_robot_skills()` reports them: description, requirements, typical duration, and a form
for the parameters built from the skill's JSON Schema. **Run** needs control and, on a real
robot, a confirmation; the result or error shows under the card. **Stop** stops the running
skill. A robot without skills says so.

## Log

The safety gate's log: counts of accepted and refused commands, the current lease holder,
the last refusal, and the list of command events (newest first: time, event, who, call,
detail). Refused commands and preemptions by another program show up here.

## Login and Users

When accounts are on ([config.md](config.md#accounts-and-login)), a login screen covers the
app until you log in. It has two tabs, "Log in" and "Register"; while there is no account,
registering asks for the setup code printed in the terminal.

The **Users** page (admins only) lists the accounts with role, status and registration time.
Approve a waiting account, or remove one.

## On a phone

The same pages, laid out for a narrow screen (760 px wide or less):

- A tab bar at the bottom replaces the side bar: the robot pages, and the e-stop in its last
  cell, in the same place on every page.
- The top bar holds the logo, the robot name, the control switch, and the language and theme
  buttons. Tap the robot name for its menu. The health chips are on the Info page; the state
  chip shows only on a fault.
- Pages are one column, and the walk pad and Hold sit above the tab bar. Sliders take
  horizontal drags only, so a vertical swipe scrolls.

## Commands always pass hiRobot's checks

Every command from hiApp goes through hiRobot's command lease, its safety gate and then the
driver. hiApp adds no shortcut around them. When the browser disconnects from a real robot,
hiApp releases control and the robot holds its pose.
