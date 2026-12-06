# 同映 · WatchRoom

[![Java 17](docs/badges/java.svg)](#技术实现) [![Spring Boot 3.5](docs/badges/spring-boot.svg)](#技术实现) [![Redis Pub/Sub](docs/badges/redis.svg)](#技术实现) [![WebRTC 画面共享](docs/badges/webrtc.svg)](#技术实现) [![Windows WebView2](docs/badges/webview2.svg)](#客户端与校园网)

一个可以自己部署的校园网观影房。房主上传影片或贴入直播链接，朋友从 **Windows 桌面客户端、电脑网页或手机浏览器** 进入同一房间，一起看、发弹幕、聊语音。房主可以先开场，后来的人会接上房间进度。

[三端实拍](#三端实拍) · [支持的片源](#支持的片源) · [快速部署](#快速部署) · [技术实现](#技术实现) · [运维与验收](#运维与验收)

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

## 在房间里可以做什么

- **邀请朋友**　在大厅创建独立房间，选择共同控制或主持人控制。朋友点链接或扫二维码入房；固定放映室会记住片单和点播进度，下次还能接着看。
- **同步观看**　点播支持一起播放、暂停和拖动。对带节目时间戳的 HLS 直播，每端根据实际显示的帧跟随同房进度最快的观众。房主也可以通过 WebRTC 把播放器的画面和声音共享给成员，由各人选择观看方式。
- **边看边聊**　弹幕跟随影片时间出现，右侧保留房间消息。全屏时也能发弹幕、评论和开麦。影片音量、其他成员的语音音量、弹幕字号、速度和透明度均可在本机独立调整。
- **现场调画质**　支持多档的片源在播放器主控栏直接显示当前档位。平台账号有单独入口；弹幕设置就在输入框旁。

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
