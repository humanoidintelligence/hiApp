# Changelog

User-facing changes in each hiApp release, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Before 0.1.0, any
release may change the interface incompatibly; such changes are listed under
"Removed" or "Changed" and marked **breaking**.

## [0.0.1] - 2026-11-27

First public release: a browser app that drives one [hiRobot](https://github.com/humanoidintelligence/hiRobot)
robot, in simulation or on real hardware, without writing code. Every command goes through
hiRobot's command lease and safety gate. Needs hiRobot 0.0.8 or later.

### Added

- **Robot picker**: every built-in hiRobot config, searchable and filtered by type (humanoid,
  arm), each opened in one of three modes: Sim, Real · read-only or Real · control.
  `--config` and `--mode` connect at start. In Sim, every config with a body model runs in
  MuJoCo; the others run on hiRobot's toy body.
- **Home page**: the 3D model of the robot posed from its joint readings (drag to orbit, scroll
  to zoom), or a camera, on a large stage; the other cameras as clickable thumbnails. A side
  panel has the base attitude and a joint history chart per limb (last 10 s) with a legend of
  live values. The 3D view also draws multi-body configs (`franka_ur5e_dual`, `ur5e_dual`).
- **Joint sliders**: a card per limb, a slider per joint within its limits. Targets are
  followed at 0.5 rad/s at most. "Align to current pose" and "Zero".
- **Control switch** that takes or releases the command lease, and shows when another
  program took it. Hold and Reset.
- **E-stop** on every page and on the Space key: calls the robot's `estop()` at once,
  outside the control loop, and refuses every command until Reset.
- **Info page**: the robot's config, joints, control rate, action modes, end effectors,
  health (battery, temperatures, faults) and link timing, with alerts.
- **Skills page**: runs the robot's own actions (walking, gestures) with parameters checked
  against each skill's schema.
- **Log page**: every command the safety gate refused or another program preempted.
- **Accounts**: listening on any address other than localhost, or `--login`, requires a
  login. The first account is the admin (registered with a setup code printed in the
  terminal); later ones wait for the admin's approval. Works behind a tunnel or reverse
  proxy.
- English and Chinese interface, light and dark theme; a phone layout.

[0.0.1]: https://github.com/humanoidintelligence/hiApp/releases/tag/v0.0.1
