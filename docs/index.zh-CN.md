# hiApp：hi 系列智能体机器人软件栈的应用

[English](./index.md) | **简体中文** · [GitHub](https://github.com/humanoidintelligence/hiApp) · [更新日志](../CHANGELOG.zh-CN.md)

hiApp 是给 hi 软件栈最终用户的网页应用。选一台机器人，看它的关节、基座、相机和健康状态，用滑条让它动、让它走路、
运行它自带的技能、让它停下，全在浏览器里完成，不用写代码。它驱动一个
[hiRobot](https://github.com/humanoidintelligence/hiRobot) `Robot`，仿真或真机都行；每条命令都经过 hiRobot 的命令租约和安全门。

<picture><source media="(prefers-color-scheme: dark)" srcset="../assets/overview-zh-dark.png"><img src="../assets/overview-zh-light.png" alt="hiApp 首页，仿真 Unitree G1：3D 模型、基座姿态和关节滑条、头部相机"></picture>

> [!WARNING]
> **状态：早期草案。** 界面可能会变。
>
> **真机安全。** 软件控制下的机器人可能伤人，也可能损坏自己。所有操作先在仿真里试。上真机时先只读，再把机器人
> 吊在架子上、用低增益，急停放在手边，机器人够得着的范围内不要有人。

## 快速开始

```bash
pip install "hirobot[sim,assets] @ git+https://github.com/humanoidintelligence/hiRobot@v0.0.15"
git clone https://github.com/humanoidintelligence/hiApp.git && cd hiApp
pip install -e '.[camera]'
hirobot assets fetch --all             # 机器人的本体模型，下载一次
hiapp                                  # 在浏览器里打开机器人选择页
hiapp --config unitree_g1_mujoco       # 启动时就连上 MuJoCo 里的 G1
```

每一步的说明、会走路的机器人、没有显示器的电脑，见[安装](install.zh-CN.md)。

## 页面

| 页面 | 内容 |
| --- | --- |
| [安装](install.zh-CN.md) | 从克隆仓库到在浏览器里连上一台仿真机器人 |
| [页面](features.zh-CN.md) | 应用里每个页面显示什么、能做什么 |
| [配置](config.zh-CN.md) | 命令行参数、环境变量、连接方式、账号、从手机和隧道访问 |
| [HTTP 接口](api.zh-CN.md) | 网页用的接口，你的脚本也能用 |
