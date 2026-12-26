# Ubuntu for OnePlus Pad 2 Pro

在一加平板 2 Pro 上运行 Ubuntu Desktop 26.04，采用 GNOME 桌面与基于上游 Linux
的设备适配内核。[English](README.en.md)

官方发布只在本仓库 [Releases](https://github.com/yzddmr6/onepluspad-2pro-mainline/releases)，免费提供。


**把平板变成一台触屏 Linux 电脑：** 原生 GNOME 桌面运行 Linux 应用，预装 GunyahVM 管理 ARM64 虚拟机，也可通过 Waydroid 运行 Android 应用并使用 Adreno GPU 加速。

## 🧭 路线选择

让一台安卓平板跑起 Linux 桌面，大致有两条路。

一条是**先跑通，再兼容**：沿用厂商的下游驱动，桌面和应用哪里不配合就改哪里，功能来得快。代价是设备的特殊之处散落在内核、桌面和应用的各个角落，彼此耦合，每升级一次系统，这些修改都要重新对一遍。

另一条是**贴近上游、分层解耦**：硬件问题回到内核和驱动里，按上游主线的方式解决；Ubuntu、GNOME 这些软件保持原样，设备通过标准接口被系统认识。这条路更慢、更难，很多问题必须追到根因才能修好。

我们选择后一条。

| | 先跑通，再兼容 | 贴近上游（本项目） |
|---|---|---|
| 内核与驱动 | 厂商下游驱动，加临时绕过 | 主线内核和上游驱动（例如 Wi-Fi 用上游 ath12k），缺的部分按上游的方式补齐，并配有设备树绑定 |
| 桌面与应用 | 修改桌面组件来适配这台设备 | 官方 Ubuntu Desktop 软件包原样安装，设备支持放在几个独立的 `erhai-*` 包里 |
| 遇到问题 | 加延时、重试、兼容层，先让它能用 | 找到根因，在出问题的那一层修好 |
| 系统升级 | 修改要逐个重新适配，容易卡住 | 跟着上游内核和 Ubuntu 正常升级 |
| 别人复用 | 依赖这一整套特定修改 | 换发行版、换同芯片设备，成本都很低 |

**为什么这样选：**

- **解耦。** 屏幕、触控、充电这些硬件差异由内核和设备树描述，桌面看到的只是标准的显示器、触摸屏和电池，不需要知道这是哪台平板。
- **升级不被绑住。** 改动越少，升级越顺：内核可以跟进上游新版本，Ubuntu 的更新照常安装。确实必须修改的少数组件（例如图形驱动 Mesa）单独打包、跟踪上游，上游支持后就撤掉。
- **修一次，大家受益。** 按上游方式解决的问题，同芯片的设备和其他发行版都能用上；上游的修复，我们也能直接拿来。
- **可复现、好维护。** 每个版本只用记下来源与校验值的原始输入装配，可以从源码重新构建；修改少、边界清楚，出了问题容易定位，不会越修越乱。

代价是功能来得慢一些，有些问题要花很长时间才能追到根因。比如默认播放器播放视频时偶发崩溃，我们没有让它退回软件渲染来回避，而是追到图形驱动里纹理编号的分配缺少同步，在 Mesa 里修好。我们愿意付出这个代价，因为这才是能长期走下去的路。

## 📮 关注与交流

项目进展、使用记录与技术交流会在以下渠道更新，欢迎反馈使用中遇到的问题。

| 公众号：熵减矩阵 | 小红书：yzddmr6 |
|:---:|:---:|
| <img src="docs/assets/gzh-qr.png" width="200" alt="公众号：熵减矩阵"> | <img src="docs/assets/xhs-qr.jpg" width="200" alt="小红书：yzddmr6"> |
| 项目进展 · 技术记录 | 使用分享 · 问题交流 |

## ⚠️ 安装前请阅读

- **适用设备**：一加平板 2 Pro，**OPD2413 / erhai / SM8750P**。支持 **12 GB / 16 GB 内存、512 GB 存储**机型，
  固件支持 ColorOS C.34 与 C.35，安装要求活动槽为 A。安装流程不适用于 OnePlus Pad 3、
  其他存储容量或分区布局。
- **安装范围**：提供 512 GB 机型的首次分区、Linux 安装及既有布局重装流程，可以选双系统或只用 Linux（见[双系统或只用 Linux](#双系统或只用-linux)）。
  首次分区会清除 Android 数据；固件与布局要求见[安装与恢复说明](docs/FLASHING.md)。
- **充电与续航** 电池温度在 0 °C 至 51 °C 以下时，兼容的 SUPERVOOC、UFCS 和 PPS 充电器可快充，高电量插入也可使用。系统随电池温度和电压调节功率，接近充满时逐步降流。兼容的 PD 或 QC 充电器可用 9 V 充电。
  Fastboot 不能作为充电方案。
  使用电池时，合上键盘套或保护套会进入休眠；电源键默认动作是锁屏，可在设置的电源页面调整。休眠时芯片进入最深的省电状态。
  空闲时按 Ubuntu 默认值变暗、熄屏，电池和弱 USB 电源下可自动休眠。具体时限和只熄屏的
  开关见[系统休眠](docs/SUSPEND.md)。
- **数据与恢复**：解锁 Bootloader 会清除用户数据。操作前请备份个人文件，准备
  匹配的原厂固件；出厂校准与设备地址必须来自本机，不可跨设备复制。
- **调试访问**：开发模式通过 USB 提供仅密钥认证的 SSH，主机公钥配置见[安装指南](docs/FLASHING.md)。

## 🚀 获取与使用

设备固件与原厂启动构建输入随仓库提供，无需手动从 ROM 提取。原厂输入版本为
**ColorOS `OPD2413_11.C.34_1340_202607031844`**，其他固件来源见[固件说明](packaging/firmware/README.md)。
构建输入由 `tools/prepare-inputs.py` 统一准备，详见构建指南。

| 我想要 | 入口 |
|---|---|
| 了解目前能用哪些功能 | [硬件支持](#硬件支持) |
| 选双系统还是只用 Linux | [双系统或只用 Linux](#双系统或只用-linux) |
| 了解 Android 与 Ubuntu 如何切换 | [双系统切换](#双系统切换) |
| 编译内核与设备组件 | [构建指南](docs/BUILD.md) |
| 查看安装条件与恢复方式 | [安装与恢复说明](docs/FLASHING.md) |
| 不自己构建、直接用发布镜像安装 | [发布版预构建镜像](docs/FLASHING.md#发布版预构建镜像) |
| 开发或调整图形组件 | [图形集成说明](docs/GRAPHICS.md) |
| 查看休眠与电源键 | [系统休眠](docs/SUSPEND.md) |
| 查看背光与亮度 | [显示与背光](docs/DISPLAY.md) |
| 点亮或排查传感器 | [SSC 传感器](docs/SENSORS.md) |
| 贡献代码或反馈问题 | [参与贡献](CONTRIBUTING.md) |
| 查看版本记录 | [Changelog](CHANGELOG.md) |

## 双系统或只用 Linux

首次分区时选一种布局：

| 布局 | Android（`userdata`） | Ubuntu `/`（`linux_rootfs`） | Ubuntu `/home`（`linux_data`） |
|---|---|---|---|
| 双系统（默认） | 200 GiB | 60 GiB | 其余，约 200 GiB |
| 只用 Linux | 16 GiB | 60 GiB | 其余，约 384 GiB |

- 两种布局只差分区工具的一个参数 `--android-gib 16`，其余安装步骤相同，见[首次准备 Linux 分区](docs/FLASHING.md#首次准备-linux-分区)。
- 只用 Linux 时，Android 不能减到 0：安装要在 Android 里通过 KernelSU 写入 Ubuntu 启动镜像。留下的 16 GiB Android 能正常开机，可以按下面的方法切回去救急。

## 双系统切换

在已安装双系统的设备上，Ubuntu 使用独立的 Linux 根分区，Android 保留自己的系统
和数据。日常切换需要重启，不重新安装系统或清空用户文件。

| 当前系统 | 切换方式 |
|---|---|
| Ubuntu → Android | 打开应用列表中的 **Switch to Android（切换到 Android）**，输入管理员密码，等待自动重启。 |
| Android → Ubuntu | 在 KernelSU 中打开 `erhai dual boot switch` 模块的 WebUI，选择 **Reboot to Ubuntu**。 |

两个系统共用同一活动启动槽；本项目的布局使用 A 槽。切换器将目标系统的
`boot`、`init_boot`、`vendor_boot` 三张启动镜像作为一组写入，读回校验后再重启；
另一套系统的镜像保存在 Linux 分区的切换存储区中。日常切换不改变活动槽。

切换过程中会写入启动分区，请勿断电或强制重启。操作条件与恢复方式见
[安装与恢复说明](docs/FLASHING.md)，实现细节见[切换器说明](switch/README.md)。

## 硬件支持

下表列出当前硬件支持与已知功能限制。开发中的功能不计入已支持范围。

✅ 可用 · 🟡 部分支持 · ❌ 尚不支持

### 平台、显示与输入

| 功能 | 器件 / 实现 | 状态 | 范围与限制 |
|---|---|---|---|
| 系统更新 | 签名 APT 源 | ✅ | 可用 Ubuntu 软件更新器或 APT 安装项目更新。 |
| 启动与存储 | SM8750P / UFS | ✅ | Ubuntu 启动与存储读写可用；双系统切换限上述分区布局。 |
| 内置显示 | 双 DSI / DSC | ✅ | 3392 × 2400，默认 120 Hz，可选 90 Hz。 |
| 触控 | Novatek NT36536 | ✅ | 支持手指触控、桌面操作与登录；手写笔单独列项。 |
| GPU 与桌面 | Adreno 830 / Freedreno / Turnip / Mesa | ✅ | GNOME 桌面、OpenGL 与 Vulkan 硬件渲染可用，Vulkan 使用 Turnip。 GPU 故障恢复失败时，应用可能无法退出，需要重启恢复。 |
| 手动亮度 | 双 KTZ8868 / 统一背光接口 | ✅ | 支持统一背光控制、手动亮度调节与熄屏。 |
| 磁吸键盘 | Pogo 键盘 / 触控板 | ✅ | 键盘输入可用，闲置和系统休眠后保持连接；键盘拔下时触控唤出屏幕键盘，吸附后隐藏。按住放大镜键时顶排为 F1～F12。 磁吸或蓝牙连接均可使用 Esc，蓝牙触控板支持按住拖动。 |
| 输入法 | IBus / Fcitx 5 | ✅ | 默认 IBus；装了 fcitx5 系输入法（如 WowType、Rime）后登录即由 Fcitx 5 接管，候选框跟随光标、可触摸点选；可选启用平板屏幕键盘（默认关闭）。 |
| 手写笔 | NT36536 笔输入 | ✅ | 默认扫描笔输入，支持压感。 |
| 笔充电 | CPS8601 | ✅ | 吸附后无线充电，Pencil 2 自动连接并通过蓝牙报告电量。 系统自带充电芯片固件。 |

### 无线与 USB

| 功能 | 器件 / 实现 | 状态 | 范围与限制 |
|---|---|---|---|
| Wi-Fi | WCN7860 / ath12k | ✅ | 联网、开机自动连接与数据传输可用；发射功率由固件和当前监管域决定，设备包保持 world `00` 监管域。5 GHz 仅被动扫描，无法开 5 GHz 热点。在关联状态下修改国家码可能导致 WLAN 固件崩溃，请勿这样操作。 |
| 蓝牙 | WCN7860 / BlueZ | ✅ | 蓝牙控制器、扫描与设备连接可用，使用原厂蓝牙固件和射频参数。 |
| USB 设备模式 | USB-C / NCM | 🟡 | USB 网络通信可用；部分插拔后要重启才恢复连接。 |
| USB 主机外设 | 键鼠、存储、网卡、数字音频 | ✅ | 经 USB-C 转 USB-A 转接头直连的 U 盘由平板供电，可识别并挂载；通过扩展坞连接鼠标无需外接 PD 电源。 |
| USB 存储格式 | UAS、exFAT、NTFS3 | ✅ | 支持 exFAT 与 NTFS3 读写及中文文件名，NTFS U 盘可在桌面自动挂载。 USB 光驱可读 ISO 9660、Joliet 和 UDF。 |
| 外接显示 | USB-C DisplayPort Alt Mode | ✅ | 支持通过 USB-C DisplayPort 连接外接显示器输出画面。 |
| 外屏声音 | DisplayPort / ALSA / PipeWire | ✅ | 外屏连接后可选择 DisplayPort 音频输出。 |

### 音视频与传感器

| 功能 | 器件 / 实现 | 状态 | 范围与限制 |
|---|---|---|---|
| 内置麦克风 | WCD939x / ALSA / PipeWire | ✅ | 默认输入与双通道采集可用，支持睡眠前后录音。 |
| 扬声器 | 六颗 AW88261 功放 / AudioReach + SKTune | 🟡 | 扬声器默认开启，可持久关闭；需配合支持 Control Link 与 SKTune 的内核及从本机原厂 ACDB 提取至 `/usr/lib/firmware/qcom/sm8750/erhai/` 的 `sktune_{pre,rx}.bin`（见[日用配置](docs/DAILY.md)）。缺失这两个文件时扬声器会在开始播放（prepare）阶段失败。当前仅实测了 `-22.5 dB` 下的 4 频点分频，VI-Sense 闭环保护尚未真机验证。2ch 前端仅在横屏 180° 互换左右声道，竖屏（90°/270°）不再随方向切换声道。 |
| USB-C 模拟音频 | WCD939x 耳机通路 | ❌ | 模拟转接头与耳麦检测未实现；数字 USB 音频见上表。 |
| 桌面播放器播放视频 | Ubuntu GStreamer 软件包 / Iris | ✅ | 默认播放器 Showtime 用硬件解码播放 H.264、H.265 与 VP9，支持拖动进度后继续播放。 |
| 视频硬件编解码 | Qualcomm Iris | ✅ | H.264、H.265 与 VP9 硬件解码（默认播放器经 GStreamer、Firefox 经 VA-API），以及 H.264、H.265 硬件编码。 |
| 前后摄像头 | SC820CS / SC1300CS | 🟡 | 默认相机应用 Snapshot 支持前后摄预览与拍照。自动白平衡采用简单的灰世界算法，单色场景可能偏色；缺少镜头阴影校正，四角偏暗；独立后摄入口支持中心和点按对焦，暗光下噪点较多。 前摄支持同一程序内反复打开。 |
| 手电筒 | 双 LED | ✅ | 快捷设置支持开关和调光。 |
| 自动旋转 | SSC / iio-sensor-proxy | ✅ | 拔下键盘时，屏幕随姿态在四个方向旋转且方向正确；吸附键盘时与笔记本一样固定方向。 |
| 自动亮度 | SSC 环境光 / GNOME | ✅ | 环境光传感器已接入 GNOME，在“设置 → 电源”中开启自动亮度后，背光随环境光调整；静置变暗与熄屏遵循 Ubuntu 默认设置。采用原厂曲线，手动调过的亮度在注销和重启后保留。 |
| 指南针与陀螺仪 | SSC / iio-sensor-proxy | ✅ | 可经 D-Bus 读取航向与角速度，挂起恢复后继续更新。 |
| 接近 | SSC | ❌ | 本机 DSP 不发布接近传感器；`libssc` 也没有 SAR 实现。 |

### 电源、时间与应用

| 功能 | 器件 / 实现 | 状态 | 范围与限制 |
|---|---|---|---|
| 合盖 | 霍尔开关 / logind | ✅ | 使用电池时，合上键盘套或保护套后约 1 秒进入休眠，打开时唤醒并亮屏；合盖期间忽略触摸。开盖状态下进入的休眠（例如空闲自动挂起），合盖再开盖不会唤醒，请按电源键。 |
| 电源键 | Linux input / GNOME | ✅ | 由 GNOME 处理，默认锁屏，可在设置的电源页面选择动作；旧的 `power-key-action` 文件不再生效。 |
| 音量键 | GPIO / PMIC PON input | ✅ | 音量上键与下键分别上报 `KEY_VOLUMEUP` 和 `KEY_VOLUMEDOWN`。 |
| 调频与测温 | SCMI / IIO / thermal | 🟡 | 调频和温度读取可用；持续负载下的温控与机身温度管理不完整。 |
| 电池信息 | qcom_battmgr / UPower | ✅ | 可读电量、容量与估计剩余时间；充电能力另列。 |
| Linux 充电 | USB 供电 / 厂商固件 / SC8547A 电荷泵 | ✅ | 电池温度在 0 °C 至 51 °C 以下时，兼容的 SUPERVOOC、UFCS 和 PPS 充电器可快充，高电量插入也可使用。系统随电池温度和电压调节功率，接近充满时逐步降流。兼容的 PD 或 QC 充电器可用 9 V 充电。 连接有线电源时，GNOME 顶栏显示电池侧净充电功率和当前充电通路。 接着有线充电器时，锁屏或合盖后屏幕关闭，系统保持唤醒，快充可持续至充满。充满后仍保持唤醒，拔线后恢复正常休眠。 可在充电菜单暂停充电并由充电器直接供电，重启保留设置。 |
| 挂起与恢复 | Linux 电源管理 | ✅ | 默认使用 s2idle，支持 CX 断电、DDR 自刷新，以及开盖、电源键和 RTC 定时唤醒；恢复后可继续使用 Wi-Fi、键盘与摄像头。固件提供的 `deep` 状态默认不使用。详见[系统休眠](docs/SUSPEND.md)。 支持插入充电线唤醒。 |
| RTC | Qualcomm PMIC RTC | ✅ | 支持时间读写。强制复位后 RTC 时间会丢失，联网后自动重新校准：证书时间检查不会阻止校时，网络拦截加密校时（NTS）时改用网络自带的时间源。校准后写回 RTC，普通重启后时间保持正确。 |
| Snap 应用 | AppArmor / snapd / 图形运行库 | 🟡 | 共用 Adreno 830 图形运行库；strict 隔离仍受 snapd 能力检测问题影响。 |
| Android 应用 | Waydroid | 🟡 | Adreno 830 硬件渲染、应用和联网；Android“省流量”不可用。见[安装指南](docs/WAYDROID.md)。 |
| 虚拟机 | Gunyah / GunyahVM | ✅ | 预装虚拟机管理器，运行 ARM64 Linux 客体。 |
| 硬件监控 | Resources | ✅ | 显示 CPU、GPU、电池与可用温度传感器。 |

## 使用与维护

打开 Ubuntu「软件更新器」，或运行 `sudo apt update && sudo apt full-upgrade`。内核更新后重启。

只在还没接入过 APT 源的旧版（v0.11.0 及更早）上运行下面三行，然后重启；已经接入的系统直接运行 `sudo apt update && sudo apt full-upgrade`。

```sh
wget -O erhai-archive-keyring_1.2_all.deb https://github.com/yzddmr6/onepluspad-2pro-mainline/releases/download/apt/erhai-archive-keyring_1.2_all.deb
sudo apt install ./erhai-archive-keyring_1.2_all.deb
sudo apt update && sudo apt full-upgrade
```

如果系统无法启动，按 [安装指南](docs/FLASHING.md)重装。


基础系统来自官方 Ubuntu Desktop，设备适配通过独立的 `erhai-*` 软件包交付，Ubuntu
软件包继续由 APT 管理。Firefox 从 Mozilla 官方 APT 源安装（`erhai-firefox`），不使用 Snap，
以便使用设备图形驱动，并经 APT 更新。部分 GNOME 组件带有设备补丁，桌面大版本升级需先核对
兼容性。

反馈问题时，请提供型号、固件与软件包版本、复现步骤及相关日志。分享前删除凭据、
序列号和个人信息；使用交流可通过顶部的公众号与小红书进行。

## 开发与贡献

| 仓库 | 内容 |
|---|---|
| [onepluspad-2pro-mainline](https://github.com/yzddmr6/onepluspad-2pro-mainline) | 设备包、用户态适配、构建工具与文档 |
| [linux-sm8750](https://github.com/yzddmr6/linux-sm8750) | Linux 内核源码、驱动、设备树与内核配置 |

构建使用的内核提交记录在 [kernel/source.json](kernel/source.json)。
构建步骤见[构建指南](docs/BUILD.md)，提交与反馈方式见[参与贡献](CONTRIBUTING.md)。

## 致谢与许可证

本项目基于 Linux、Ubuntu、GNOME、Freedreno/Mesa 和 Linux Qualcomm 社区的成果。
设备适配参考了 [ROCKNIX](https://github.com/ROCKNIX/distribution)、OnePlus 与 LineageOS
的相关工作，并复用了 AudioReach 和 SSC 传感器栈的实现。

除文件另有声明外，项目原创集成代码采用 **GPL-2.0-only**。Linux 内核与第三方组件
保留各自许可证和作者声明。详见 [LICENSE](LICENSE)、[NOTICE](NOTICE) 与
[固件来源及分发限制](packaging/firmware/README.md)。
