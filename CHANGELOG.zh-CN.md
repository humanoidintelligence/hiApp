# 更新日志

每个 hiUI（原名 hiApp）版本用户看得到的变化，新的在上面。格式参照
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。0.1.0 之前任何版本都可能有不兼容的改动，
这类改动列在"移除"或"变更"下，并标 **不兼容**。

## [0.0.8] - 2026-12-15

走路用的 extra 改从 PyPI 装 hiWBC。

### 变更

- `pip install 'hiui[wbc]'` 从 PyPI 装 hiWBC 0.0.8 或更新版本，原来是从 git 仓库装 hiWBC 0.0.7。
  安装说明里的 hiRobot 也改从 PyPI 装。

## [0.0.7] - 2026-12-15

hiApp 改名为 hiUI。

### 变更

- **不兼容**：hiApp 改名为 hiUI。包名是 `hiui`（`pip install hiui`、`import hiui`），命令是 `hiui`，
  仓库和在线文档搬到 <https://github.com/humanoidintelligence/hiUI> 和 <https://humanoidintelligence.github.io/hiUI/zh-CN/>。
  数据目录是 `~/.cache/hiui`，对应环境变量 `HIUI_HOME`；另外两个环境变量是 `HIUI_DATA`、`HIUI_VIZ`。
  已有的 `~/.cache/hiapp/users.json` 或 `~/.hiapp/users.json` 在 `~/.cache/hiui/users.json` 出现前继续用；
  没设 `HIUI_HOME` 时仍读 `HIAPP_HOME`。`HIAPP_DATA`、`HIAPP_VIZ` 不再读。浏览器里保存的语言、主题和上次连接设置会丢一次。

## [0.0.6] - 2026-12-13

在线文档、一个用脚本让机器人走路的示例，账号文件换了默认位置。需要 hiRobot 0.0.15。

### 新增

- 在线文档 <https://humanoidintelligence.github.io/hiApp/zh-CN/>，中英文：安装、各个页面、配置和 HTTP 接口。
  同样的内容在 `docs/` 里。
- `examples/walk_over_http.py` 用脚本通过 HTTP 接口让 MuJoCo 里的 Mondo Beni 走路（要 `hiapp[wbc]`）；
  `examples/README.md` 列出所有示例。示例在源码包里，不在 wheel 里。

### 变更

- **不兼容**：账号文件默认改为 `~/.cache/hiapp/users.json`，新增环境变量 `HIAPP_HOME` 改这个目录（`--users` 仍然指定文件）。
  只有旧的 `~/.hiapp/users.json` 时，hiApp 继续用它，并在启动时提示新的默认位置；把文件挪过去就换过来了。
  hiApp 不会替你挪动或删除文件。

## [0.0.5] - 2026-12-12

支持 hiRobot 新增的仿真机器人，它们都能走路；Mondo Beni 的轮子可以按速度控制。需要 hiRobot 0.0.15。

### 新增

- 支持 hiRobot 新增的 MuJoCo 机器人：Mondo Beni（`mondo_beni_mujoco`）、EngineAI PM01 和 T800
  （`engineai_pm01_mujoco`、`engineai_t800_mujoco`）、RoboParty RPO 和 RP1（`roboparty_rpo_mujoco`、
  `roboparty_rp1_mujoco`）。关节按肢体分组（左 / 右腿、手臂、轮子、头），显示短名。
- 装了 `hiapp[wbc]` 时，它们在运控页都有走路控制器（Beni Loco、EngineAI Loco、RoboParty Loco），
  和 G1 一样用键盘或方向键走。
- 关节控制下，Mondo Beni 的轮子是 rad/s 的速度滑条（±10）：按住滑条时转，松手或关掉页面就停。
  走路控制器在管轮子时不提供这个滑条。没有平衡控制时 Beni 的轮子一转很快就会倒，所以放在地上只能看轮子有没有反应。
- 信息页新增**机器人附加读数**：机器人随每次观测报告的数值，比如 Beni 的头部陀螺仪（`head_angular_velocity`）。
  不报告的机器人不显示这一区。
- 本机没有模型文件的仿真机器人，在选择页和运控页标**模型未安装**，不能连接；卡片上写了怎么把模型放好
  （hiRobot 的 `fetch_hint`）。hiApp 运行时装上的模型马上就能用。

### 变更

- 走路速度按每个控制器测过的范围，每个轴可以只有一个方向，也可以是 0。机器人不能走的方向，方向键是灰的。
  要有最低速度才迈得开步的机器人（EngineAI PM01 前进，0.4 m/s），按住键时速度不会低于它，速度滑条也从这个最低速度起算。
- hiApp 需要 hiRobot 0.0.15 或更新版本（原来是 0.0.14）；`hiapp[wbc]` 装 hiWBC 0.0.7（原来是 0.0.4）。

## [0.0.4] - 2026-12-11

RGB-D 相机的深度图，以及 hiRobot 新增的 Pollen Robotics 机器人。需要 Python 3.10 和 hiRobot 0.0.14。

### 新增

- 支持 hiRobot 的 Pollen Robotics 配置，3D 模型都能显示：Reachy Mini（`pollen_reachy_mini`、
  `pollen_reachy_mini_mujoco`，要先 `pip install 'hirobot[reachy_mini]'`）和 microduck（`pollen_microduck`、
  `pollen_microduck_mujoco`）。
- 相机页在 RGB-D 相机的彩色图旁边显示深度图，用伪彩色从 0.2 m（蓝）到 5 m（红），并显示最近和最远的读数。
  没有读数的像素画成黑色。深度来自 hiRobot 的 `Observation.depth`，只有配置了 `depth: true` 的相机才有，
  比如仿真 Unitree G1 的头部相机。
- 首页的相机缩略图里，RGB-D 相机的彩色图后面多一张深度图。点它放到主画面上，标题里有色标和最近、最远的读数。

### 变更

- **不兼容**：hiApp 需要 Python 3.10 或更新版本（原来是 3.9）。hiRobot 的 MuJoCo 仿真要 mujoco 3.16，
  它没有 Python 3.9 的版本。
- hiApp 需要 hiRobot 0.0.14 或更新版本（原来是 0.0.9）。

## [0.0.3] - 2026-11-29

修了老版本 MuJoCo 上的 3D 视图。

### 修复

- MuJoCo 4.0 以前的版本（Python 3.9 装到的就是）上，3D 视图又能显示傅利叶 GR1T1 和 GR1T2 了：之前报
  "Error opening file"，因为 MuJoCo 到 URDF 文件自己所在的文件夹里找所有网格。

## [0.0.2] - 2026-11-28

能让跑全身控制器（hiWBC）的机器人走路，新增运控页，首页换了布局，修了 3D 视图。需要 hiRobot 0.0.9。

### 新增

- **全身控制的机器人**（配置里带 hiWBC 的 `wbc` layer）：hiApp 不再给它们发关节目标（控制器会拒绝）。用 W/S（前后）、
  A/D（左右）、Q/E（转向）或首页的方向按钮让它走，有速度滑条。松开就站住（`hold()`，用控制器自己的站立）。只有控制器
  不管的关节有滑条。接口 `POST /api/velocity`。机器人卡片打"全身控制"标签。仿真里机器人站着时，时间也照常走。
- `wbc` 可选依赖：`pip install 'hiapp[wbc]'`（Python 3.10 或更新）装上 hiWBC 0.0.4，用来让全身控制的机器人走路，也有运控页。
- assembly 里一个 part 带 `wbc` layer（`layers: [{type: wbc, part: g1}]`）也能走：这个 part 走路，其他 part 的关节有滑条。
- **运控页**：带运控的机器人导航里多一项"运控"（装了 hiWBC 时，自由站立的 MuJoCo G1 有 SONIC 和 Unitree LSTM）。
  每个运控一张卡片，写它驱动哪些关节、速度上限、模型文件齐没齐；切换会用那个运控重连仿真。暂时只能在仿真里切换。
  吊着的 G1 会提示换成自由站立的。接口 `GET` / `POST /api/motion`。
- 在地址栏改 `#` 后面的页面名，就打开那一页。

### 变更

- 机器人列表不再单独列出运控配置（`g1_sonic`、`g1_unitree_loco`）：它们挂在基础机器人的卡片上（"运控 ×2"），
  在运控页里选。`--config g1_sonic` 照样能用。
- 首页布局：左侧导航改成 64 px 图标栏（首页、信息、运控、技能、日志）；3D 铺满页面，左边一张卡片，相机在右上，
  方向键、速度和"保持"在右下。卡片里是基座姿态和关节滑条，内容多时在卡片里上下滚动；关节历史曲线和"部件"标签去掉了。
  相机换到大区域时贴着卡片右边显示。3D 的"重置视角"按钮在左下说明行的末尾。手机上控制区在底部标签栏上方。
  **复位**从首页挪进机器人菜单（点机器人名），手机上也能打开这个菜单。
- 基座姿态：地平仪和横滚 / 俯仰 / 偏航在框里居中；固定基座的机器人只显示"固定基座"。
- 窄窗口：宽度不到 1100 px 时，顶栏的健康徽标只剩图标（鼠标停上去看数值），连接方式标签去掉仿真器名；手机上状态徽标
  只在出故障时显示。
- 机器人搜索也匹配机器人 id 和类型，空格、`_`、`-` 当成一样。
- 副标题改为 "An App for hi-Series Agentic Robot Software Stacks"（README、`hiapp --help`）。

### 修复

- 3D 视图：带 Inspire 手的 Unitree H1 手指和腰会动；URDF 机器人（Fourier GR1T1 / GR1T2）画的是外观网格，不再是碰撞用的圆柱；
  摔倒的机器人画在它倒下的地方。
- 状态栏的控制频率是真实的平均值（100 Hz 的 GR2 之前显示 140–159 Hz）。
- 切换机器人时地平仪复位；断开后状态栏清空。
- 中文关节名全部翻译（手指、平转、抬升、前臂等）；ALOHA 两只手臂的夹爪名字一致；英文写 "1 camera"、"1 end effector"；
  固定基座机械臂的"没有运控"说明不再说机器人会倒。
- CI：Python 3.9 在 Ubuntu 24.04 上跑；没下载 G1 模型时跳过 MuJoCo 相机测试。

## [0.0.1] - 2026-11-27

首个公开版本：在浏览器里操作一台 [hiRobot](https://github.com/humanoidintelligence/hiRobot) 机器人，仿真和真机都行，
不用写代码。每条命令都经过 hiRobot 的命令租约和安全门。需要 hiRobot 0.0.8 或更新版本。

### 新增

- **机器人选择页**：列出 hiRobot 的所有内置配置，可搜索、按类型（人形、机械臂）筛选，每个可用三种模式打开：
  仿真、真机 · 只读、真机 · 控制。`--config` 和 `--mode` 让启动时直接连上。仿真模式下，有本体模型的配置都在
  MuJoCo 里跑，其他的跑 hiRobot 的 toy 本体。
- **首页**：大区域显示按关节读数摆好姿态的机器人 3D 模型（拖动旋转，滚轮缩放）或某个相机；其他相机是可以点的小图。
  侧边面板有基座姿态和每个肢体一张的关节历史曲线（最近 10 秒），图例带实时数值。3D 视图也能显示多本体配置
  （`franka_ur5e_dual`、`ur5e_dual`）。
- **关节滑条**：每个肢体一张卡片，每个关节一个滑条，范围是关节限位。机器人最快按 0.5 rad/s 跟随目标。
  还有"对齐当前姿态"和"回零"。
- **控制开关**：获取或释放命令租约，别的程序接管时会显示出来。还有"保持"和"复位"。
- **急停**：每个页面都有，空格键也行。立刻调用机器人的 `estop()`，不经过控制循环；之后拒绝所有命令，直到复位。
- **信息页**：机器人的配置、关节、控制频率、动作模式、末端执行器、健康状态（电量、温度、故障）和链路时延，带告警。
- **技能页**：运行机器人自带的动作（走路、手势），参数按每个技能的说明检查后才发出。
- **日志页**：列出被安全门拒绝、被别的程序接管的每条命令。
- **账号**：监听本机以外的地址，或带 `--login` 时，要先登录。第一个账号是管理员（用终端里打印的初始化码注册），
  之后的账号等管理员批准。可以放在隧道或反向代理后面用。
- 中英文界面，浅色和深色主题，手机布局。

[0.0.8]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.7...v0.0.8
[0.0.7]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.6...v0.0.7
[0.0.6]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.5...v0.0.6
[0.0.5]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.4...v0.0.5
[0.0.4]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/humanoidintelligence/hiUI/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/humanoidintelligence/hiUI/releases/tag/v0.0.1
