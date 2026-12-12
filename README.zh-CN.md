# 👋 hiApp：面向 hi 系列智能体机器人软件栈的应用

<div align="center">

**作者：**[人形智能小组](https://humanoidintelligence.github.io)

[OpenMOSS](https://openmoss.ai) / [上海创智学院](https://www.sii.edu.cn/) / [复旦大学](https://www.fudan.edu.cn/)

[English](./README.md) | **简体中文** · **文档：** [更新日志](CHANGELOG.zh-CN.md) · [贡献指南](CONTRIBUTING.md)

**配套项目：** [hiRobot](https://github.com/humanoidintelligence/hiRobot) · [hiWBC](https://github.com/humanoidintelligence/hiWBC) · [hiVLA](https://github.com/humanoidintelligence/hiVLA) · [hiTool](https://github.com/humanoidintelligence/hiTool) · [hiAgent](https://github.com/humanoidintelligence/hiAgent)

</div>

<picture><source media="(prefers-color-scheme: dark)" srcset="assets/overview-zh-dark.png"><img src="assets/overview-zh-light.png" alt="hiApp 首页，仿真 Unitree G1：3D 模型、基座姿态和关节滑条、头部相机"></picture>

> [!WARNING]
> **状态：早期草稿。** 下面的界面可能会变。
>
> **真机安全。** 受软件控制的机器人可能伤人，也可能损坏自身。所有操作先在仿真里试。
> 上真机时先只读，再把机器人吊在吊架上、用低增益，急停放在手边，它够得着的范围内不站人。

<!-- toc -->

<details>
<summary><b>目录</b></summary>

- [简介](#简介)
- [快速开始](#快速开始)
- [界面操作](#界面操作)
- [访问方式](#访问方式)
- [联系方式](#联系方式)
- [许可证](#许可证)

</details>

<!-- /toc -->

## 简介

hiApp 是给 hi 栈最终用户的网页应用。选一台机器人，看它的关节、基座、相机和健康状态，用滑条让它动，
运行它自带的技能，让它停下，全在浏览器里做，不用写代码。第一版驱动一个
[hiRobot](https://github.com/humanoidintelligence/hiRobot) `Robot`；agent（hiAgent）、遥操作和评测以后作为模块加进同一个界面。

每条命令都走 hiRobot 的整个栈：命令租约、安全门，然后是驱动。hiApp 不加任何绕过它们的捷径。

## 快速开始

hiApp 需要 hiRobot 0.0.15 或更新版本，先装它：

```bash
pip install "hirobot[sim,assets] @ git+https://github.com/humanoidintelligence/hiRobot@v0.0.15"
git clone https://github.com/humanoidintelligence/hiApp.git && cd hiApp
pip install -e '.[camera]'
hiapp                                  # 在浏览器里打开机器人选择页
hiapp --config unitree_g1_mujoco       # 启动时就连上 MuJoCo 里的 G1
```

仿真模式下，有本体模型的配置都在 MuJoCo 里跑（先用 `hirobot assets fetch --all` 下载一次模型）；
没有模型的配置跑 hiRobot 的简易 toy 本体，它的相机显示"还没有画面"。没有显示器的机器上设 `MUJOCO_GL=egl`。

装 `hiapp[wbc]`（`pip install -e '.[camera,wbc]'`）就能让全身控制的机器人走路，并有运控页；它会装上
[hiWBC](https://github.com/humanoidintelligence/hiWBC) 0.0.7。

## 界面操作

1. **选机器人。** 不带 `--config` 启动时，首页列出所有内置配置；点一个，选**仿真**（随便试）、**真机 · 只读**
   （只看，不会动）或**真机 · 控制**。左上角的机器人名字点开是菜单，可以切换机器人或断开。
   本机没有模型文件的仿真机器人标**模型未安装**，不能连接，卡片上写了怎么把模型放好。
2. **获取控制。** 机器人名字旁边的**控制**开关获取命令租约；没有控制时页面只能看。真机上会先确认。
3. **首页。**
   - 大区域显示一个画面：**3D 模型**（拖动旋转，滚轮缩放）或某个相机。**右上角的小图可以点**：点哪个，
     哪个相机或 3D 模型就换到大区域。
   - **左边的卡片**里是基座姿态（浮动基座的机器人）和关节滑条，内容多时在卡片里上下滚动（见第 4 条）。
   - 带全身控制器的机器人用 **W/S/A/D/Q/E** 或右下角的方向键走路，有速度滑条；松开就站住。速度不超出控制器测过的范围：
     机器人不能走的方向是灰的；要有最低速度才迈得开步的机器人（EngineAI PM01），按住键时发出的速度不会低于它。
   - **保持**让机器人停在当前姿态。机器人菜单里的**复位**让机器人回到初始姿态。
4. **关节滑条。** 每个肢体一组（点组名展开），每个关节一行：拖滑条设目标（机器人最快按 0.5 rad/s 跟随），点一行就在上方
   曲线图里画这个关节；筛选框按名字找关节。**对齐当前姿态**把目标都设成实测姿态；**回零**让所有关节去 0
   （在限位以内）。轮子（Mondo Beni 的）是 rad/s 的速度滑条：按住滑条时转，松手或关掉页面就停。没有平衡控制时，
   Beni 的轮子一转很快就会倒，所以放在地上只能看轮子有没有反应。
5. **其他页面**（左侧栏）：**信息**有机器人参数、健康状态和链路时延，机器人报告额外读数时还有**机器人附加读数**
   （Beni 的头部陀螺仪）；**运控**（带运控的机器人）在仿真里选全身控制器，Unitree G1、Mondo Beni、EngineAI PM01 和
   T800、RoboParty RPO 和 RP1 都有；**技能**带参数运行机器人自带的动作
   （走路、手势）；**日志**列出被安全检查拒绝或被别的程序接管的命令。
6. **急停**在右上角，也可以按**空格键**：机器人立刻停下。页面变红，所有命令都被拒绝，直到点**复位**。

底部状态栏显示控制循环频率和观测时延，点告警计数打开信息页。**EN / 中** 和主题按钮切换语言和浅色 / 深色。

## 访问方式

能打开网页的人就能让机器人动，所以只要别的机器能连上，hiApp 就要求登录。

### 本机

```bash
hiapp --config unitree_g1_mujoco
# hiApp: http://127.0.0.1:8600/
```

默认听 `127.0.0.1:8600`：只有这台电脑能打开，不用账号。`--port` 换端口。

### 内网（同一网络里的手机或电脑）

```bash
hiapp --host 0.0.0.0 --config unitree_g1_mujoco
# hiApp: http://127.0.0.1:8600/
# hiApp on the network: http://192.168.1.20:8600/   <- 在另一台设备上打开这个
# hiApp accounts: ~/.hiapp/users.json
# hiApp setup code: 1a2b3c4d  (no accounts yet: register the admin with this code)
```

- 听本机以外的任何地址都要账号。第一个注册的账号是管理员，注册时要填终端里打印的初始化码；之后注册的账号要等
  管理员在"用户管理"页批准。账号存在 `~/.hiapp/users.json`（用 `--users` 改）。登录保持 30 天，重启服务不掉。
- 打印的内网地址是默认路由那张网卡的。机器有几张网卡（有线、Wi-Fi、VPN）时，另一台设备可能要用别的网卡地址（`ip addr`）。
- 打不开时检查：两台设备在同一网段、Wi-Fi 没开客户端隔离、防火墙放行了端口（`sudo ufw allow 8600/tcp`）。
- 普通 HTTP 会把密码暴露给网络上能抓包的人，只在可信网络里用。

### 外网（经隧道）

在 NAT 后面的机器外网连不进来。隧道从本机主动连出去，把 HTTPS 请求转到本机端口，不用开端口、不用 sudo。
例如 [Cloudflare 临时隧道](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/)：

```bash
# 终端 1：只听本机，并要求登录（--login）
hiapp --login --config unitree_g1_mujoco --no-browser
# 终端 2：打印 https://<随机名>.trycloudflare.com
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8600
```

- 一定要加 `--login`：隧道从 `127.0.0.1` 连进来，不加就不要求登录。本机上的反向代理（nginx、Caddy）也一样。
- 隧道带 `X-Forwarded-Proto: https`，登录 cookie 会加 Secure。代理要转发 `/api/stream` 的 WebSocket 升级请求。
- 临时隧道的网址每次启动都变，没有可用性保证。固定网址要 Cloudflare 账号和域名，或用别的隧道（Tailscale、frp）。

## 联系方式

- [Peng Li](https://artpli.github.io): pengli.ds [at] gmail.com
- [Xipeng Qiu](https://xpqiu.github.io): xpqiu [at] fudan.edu.cn

## 许可证

Apache-2.0。
