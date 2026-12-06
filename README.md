# 同映 · WatchRoom

[![Java 17](docs/badges/java.svg)](#技术实现) [![Spring Boot 3.5](docs/badges/spring-boot.svg)](#技术实现) [![Redis Pub/Sub](docs/badges/redis.svg)](#技术实现) [![WebRTC 画面共享](docs/badges/webrtc.svg)](#技术实现) [![Windows WebView2](docs/badges/webview2.svg)](#客户端与校园网)

一个可以自己部署的校园网观影房。房主上传影片或贴入直播链接，朋友从 **Windows 桌面客户端、电脑网页或手机浏览器** 进入同一房间，一起看、发弹幕、聊语音。房主可以先开场，后来的人会接上房间进度。

[三端实拍](#三端实拍) · [房间功能](#房间功能) · [支持的片源](#支持的片源) · [快速部署](#快速部署) · [技术实现](#技术实现) · [运维与验收](#运维与验收)

## 三端实拍

同一场直播，三种观看方式。点击截图可查看原图。

<table>
  <tr>
    <th width="68%">Windows 桌面客户端</th>
    <th width="32%">手机端 · 浏览器竖屏</th>
  </tr>
  <tr>
    <td><a href="docs/screenshots/live-room.png"><img src="docs/screenshots/live-room.png" alt="Windows 客户端内的直播播放器、讨论区和语音入口"></a></td>
    <td rowspan="3" valign="top"><a href="docs/screenshots/mobile-live.jpg"><img src="docs/screenshots/mobile-live.jpg" alt="手机实拍，同一直播下方的画质选择、弹幕输入与三人房间"></a></td>
  </tr>
  <tr><th>网页端 · 电脑浏览器</th></tr>
  <tr><td><a href="docs/screenshots/theater-discussion.png"><img src="docs/screenshots/theater-discussion.png" alt="电脑网页端观看同场直播，右侧显示房间成员与讨论"></a></td></tr>
</table>

<details>
<summary>查看 Windows 桌面客户端的观影大厅</summary>

![Windows 桌面客户端的观影大厅，支持创建房间和通过邀请加入](docs/screenshots/lobby.png)

</details>

## 房间功能

### 邀请朋友入房

在大厅创建房间，选择由房主主持或允许成员共同控制。点「邀请好友」即可复制链接，也可以让身边的朋友用手机扫码。房主可以随时开场，后来的人会接上房间进度；固定放映室还会保存片单和点播进度。

<a href="docs/screenshots/invite-dialog.png"><img src="docs/screenshots/invite-dialog.png" width="640" alt="Windows 客户端的邀请好友窗口，提供二维码、邀请链接和复制按钮"></a>

*公开演示图中的二维码和链接指向本仓库。实际房间生成的是入房邀请。*

### 选片、共享与查看画质

播放器主控栏可以直接切换片源提供的画质。下图是播放器下方的四个面板。

![播放器下方展开的平台账号、画面共享、播放信息和片单](docs/screenshots/room-controls.png)

| 页面组件 | 可以做什么 |
| --- | --- |
| 平台账号 | 查看当前播放身份、解除绑定；房主可授权成员使用当前片源 |
| 画面共享 | 房主选择要共享的画面，将画面和声音通过 WebRTC 发给成员；成员可在自己的片源和房主画面之间切换 |
| 播放信息 | 查看实际解码分辨率和当前分片码率；在支持的直播源上可核对各画质档位 |
| 片单 | 粘贴视频或直播链接，也可上传本地文件；在房间内查看待播影片、播放下一部或投票切片 |

### 边看边聊

点播时，房间成员可以一起播放、暂停和拖动。对带节目时间戳的 HLS 直播，播放器根据实际显示的帧跟随同房进度最快的观众。弹幕随影片时间出现，讨论区保留消息；全屏时也能发弹幕、评论和开麦。影片音量、每位成员的语音音量，以及弹幕字号、速度和透明度都能在本机单独调整。[查看网页端的全屏互动](docs/screenshots/theater-discussion.png)

## 支持的片源

本地 MP4 / WebM、视频直链、HLS 直播、B 站视频与直播、YouTube 视频与直播、腾讯视频，以及虎牙、斗鱼和抖音直播。

## 快速部署

在 Linux 上准备 JDK 17 或更高版本、Maven、Redis Server、HAProxy、FFmpeg、Python 3.10+、Pillow 和 DejaVu 字体。首次启动会用 FFmpeg 的 libvpx 与 libx264 编码器生成本地演示片和校时直播源。例如在 Ubuntu 24.04，可先用下列命令安装运行依赖。

```bash
sudo apt install openjdk-17-jdk maven redis-server haproxy ffmpeg python3-pil python3-venv fonts-dejavu-core openssl git curl
```

克隆仓库，指定可写的数据目录，然后启动服务。

```bash
git clone https://github.com/yeruoxiangchen/watch_room.git
cd watch_room
export WATCH_DATA="${XDG_DATA_HOME:-$HOME/.local/share}/watch-room"
export JAVA_HOME="$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")"
bash run.sh build
bash run.sh start
bash run.sh status
```

打开 **http://127.0.0.1:19840/**，选择「创建房间」，上传一段视频并点击「开场」。再用另一个浏览器窗口打开邀请链接，拖动进度条就能看到另一端跟随。默认入口监听本机；要让手机和朋友加入，按下一节启用局域网地址。停止服务使用 `bash run.sh stop`。

需要解析虎牙、斗鱼或抖音的游客线路时，运行 `bash run.sh setup-live`。它将独立的 Python 环境装到 `$WATCH_DATA/tools`。上传文件、Redis 持久化数据和日志也都归入 `$WATCH_DATA`。

## 客户端与校园网

- **手机与电脑浏览器**　首次部署时在启动前把服务器的私有 IPv4 写入 `$WATCH_DATA/campus-address`，运行 `bash scripts/campus_tls.sh` 生成该地址的证书。设备信任生成的公开 CA 后，从 `https://服务器内网IP:19843/` 进大厅，再复制邀请链接。麦克风和标签页采集需要受信任的 HTTPS 或 localhost。[证书与语音配置](docs/guide.md#开麦和个人观看设置)
- **Windows 10/11 x64**　客户端与网页共用房间，支持拖入本地影片、邀请唤起、置顶和小窗，运行时使用 .NET Framework 4.8 与 WebView2。部署者可在 Linux 上用 .NET SDK 8、NSIS 3、OpenSSL、curl 和 unzip 运行 `bash scripts/build_desktop.sh`，生成后可从该部署的大厅下载。[Windows 源码](desktop/windows) · [打包脚本](scripts/build_desktop.sh)
- **更换服务地址**　桌面端和直播扩展都校验房间来源。部署到自己的地址时，需同步调整 [Campus.cs](desktop/windows/Campus.cs)、[桌面桥接入口](desktop/windows/Program.cs)、[扩展匹配规则](desktop/live-extension/manifest.json) 和[扩展桥接入口](desktop/live-extension/room-bridge.js)，再重新构建服务和客户端。

## 技术实现

| 层次 | 技术栈 | 设计与职责 |
| --- | --- | --- |
| 房间服务 | Java 17、Spring Boot、WebSocket、Redisson | 两个应用节点共用房间状态。Redis Lua 原子校验主持权限与指令版本，再更新状态，避免过期操作覆盖新进度 |
| 广播与接入 | Redis Pub/Sub、Redis AOF、HAProxy | 房间事件跨节点广播，每个连接有独立发送队列。慢连接保留有序回执、合并过时的播放状态；断线后从最新快照恢复 |
| 播放与互动 | HTML5 Video、hls.js、dash.js、mpegts.js、Danmaku、Web Audio、WebRTC | 按片源选择播放器。语音经 WebSocket 传输，在收听端按成员混音；房主画面共享走 WebRTC |
| 桌面与运维 | C#、WinForms、WebView2、NSIS；Prometheus、Alertmanager、Grafana | 桌面端管理播放窗口与进程恢复。管理员在独立入口排查房间问题，发布时逐节点探测、切换与回退 |

同机部署使用一个 HAProxy、两个 Java 进程和一个 Redis 实例。它能演练应用节点退出后的重连；网关与 Redis 仍是这套部署的单点。[房间协议与故障恢复](docs/guide.md#实现)

## 运维与验收

| 想验证什么 | 仓库入口 |
| --- | --- |
| 上传的影片能否跨端拖动、全屏与开麦 | [多端观影测试](scripts/viewing_check.py) 使用 8 个隔离的浏览器会话接入两个节点，其中 3 端使用测试麦克风校验实际收到的音频 |
| 一次播放操作能否通知所有连接 | [广播测试](scripts/browser_test.py) 在本机建立 64 个 WebSocket 连接，检查 8 次指令共 512 次状态投递 |
| 切画质后加载的是否真是另一条流 | [画质测试](scripts/live_quality_switch_check.py) 使用可区分的视频帧核对解码结果，也检查两个档位返回相同分片的情况 |
| 节点退出、观众卡住时怎么恢复 | [节点故障演练](scripts/reliability.py) 在隔离环境终止一个节点；[管理员恢复流程](docs/guide.md#管理员入口与故障处理)按房间定位问题，可请求重新同步或重新加载片源 |

运行浏览器测试需安装 Python Playwright 及其 Chromium，并设置 `PLAYWRIGHT_PYTHON` 与 `PLAYWRIGHT_BROWSERS_PATH` 指向本机安装位置。在服务运行时执行 `bash run.sh viewing` 或 `bash run.sh test`，结果写入 `$WATCH_DATA/checks/`。[完整使用与运维手册](docs/guide.md) · [滚动发布与回退](docs/guide.md#滚动发布与恢复)

首页直播截图用于展示播放器与房间互动，画面中的节目及平台标识归原权利人。大厅展示的《Sintel》预告来自 Blender Foundation，采用 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)。
