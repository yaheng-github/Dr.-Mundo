# Dr. Mundo

电脑控制 **iPhone / 安卓手机** 模拟跑步的可视化工具 —— 插上数据线，在浏览器里拖路径、调速度、点开始。
（程序内部名字叫 FakeRun Hub，界面上显示的是它。）

![主界面](docs/screenshots/01-main.jpg)

## 快速开始（5 分钟）

**准备**：Windows 10 / 11（64 位）、能联网、电脑上有 Python 3.10 以上（没有的话安装向导会提示你装）

1. **下载** —— 直接下载 **[Dr.-Mundo-v1.0.zip](https://github.com/yaheng-github/Dr.-Mundo/releases/download/v1.0/Dr.-Mundo-v1.0.zip)** 并解压到任意文件夹
   （也可以点右上角绿色 `Code` → `Download ZIP`，或 `git clone https://github.com/yaheng-github/Dr.-Mundo.git`）
2. **安装** —— 双击 `一键安装.bat`，在弹出的窗口里**选一个安装位置**（建议 `D:\FakeRunHub`），等向导跑完
   向导会把程序、独立的 Python 环境、adb、配置全部装进这个文件夹；电脑插着安卓手机的话，会顺手把 App 装上
3. **启动** —— 双击桌面「FakeRun Hub」图标（或安装位置里的 `启动.bat`），管理员授权点「是」，浏览器自动打开
4. **开跑** —— 顶部选手机 → 点「检测设备」→ 选页签 → 填中心速度 → 点「开始」

| 北邮沙河 | 运行中 | 自定义路径 |
| --- | --- | --- |
| ![](docs/screenshots/02-shahe.jpg) | ![](docs/screenshots/03-running.jpg) | ![](docs/screenshots/04-custom.jpg) |

### 手机怎么连（二选一）

**iPhone / iPad**（需要 iOS 17 以上）

1. Windows 上装 iTunes（或「Apple 设备」驱动），否则电脑认不出手机
2. 手机：设置 → 隐私与安全性 → **开发者模式** 打开（会要求重启一次）
3. 数据线连电脑，手机解锁，弹出「信任此电脑」点**信任**
4. 界面顶部选「iPhone / iPad」→ 点「检测设备」，显示绿色就能开始

**安卓手机**

1. 手机：设置 → 关于手机 → 连点 7 次「版本号」→ 开发者选项 → 打开 **USB 调试**
2. 数据线连电脑，弹窗点**允许**
3. 开发者选项 → **选择模拟位置信息应用** → 选 **FakeGPS**（安装向导会自动把 App 装到手机上）
4. 打开一次 FakeGPS，给它「位置」权限
5. 界面顶部选「Android」→ 点「检测设备」，显示绿色就能开始

> 只想先看看界面、不插手机：启动时加 `--dry-run`（例如 `启动.bat --dry-run`）。
> 安装位置是自包含的，以后只管那一个文件夹；想换位置就删掉它重新安装。

---

## 1. 界面说明

```
┌ 顶部栏：手机类型 | 检测设备 | 中心速度(m/s) | 开始 / 停止 | 使用帮助 | 状态/里程/用时/配速/圈数 ┐
├ 页签：  北邮本部 | 北邮沙河 | 自定义路径                        底图：卫星 / OSM / 高德 ┤
│ 左侧面板                         │                    地图                              │
│  · 路线信息（控制点数、一圈长度）  │   黄色线 = 路线    红色圆点 = 可拖拽的路径点         │
│  · 保存修改 / 恢复默认 / 清空      │   蓝色线 = 已跑轨迹 蓝色圆点 = 手机当前模拟位置      │
│  · 自定义页签：搜索、定位、导入、   │                                                      │
│    保存到路线库、已保存列表         │                                                      │
│  · 日志                           │                                                      │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

界面上**唯一需要调的参数就是「中心速度」**（单位 m/s，旁边会显示对应配速，比如 3.0 m/s ≈ 5'33"/km）。
路径位置和速度的随机扰动是自动的，幅度可以在 `config.yaml` 里改。

---

## 2. iPhone / iPad 怎么连（详细）

**需要准备**：数据线、Windows 电脑、已安装 iTunes（或「Apple 设备」驱动）。

1. **装驱动**：Windows 上必须装 iTunes（或从 Microsoft Store 装「Apple Devices」），否则电脑认不出 iPhone。
2. **开开发者模式**（只需一次）：
   手机 `设置 → 隐私与安全性 → 开发者模式` 打开 → 手机会要求**重启** → 重启后输密码确认。
   （如果这一项没出现，先把手机连上电脑并打开一次 Xcode 之外的工具，或者在「设置 → 通用 → 关于本机」里连点版本号也可以触发开发者选项）
3. **插线**：数据线连电脑，手机保持**解锁**，弹出「信任此电脑」点 **信任**。
4. **检测**：界面顶部选「iPhone / iPad」→ 点「检测设备」。
   - 显示绿色「设备名 · 系统版本」= 可以开始
   - 显示红色 = 按日志里的提示逐条处理（常见：没开开发者模式、手机锁屏、没装 iTunes）
5. **开始**：选页签 → 填中心速度 → 点「开始」。
6. **结束**：点「停止」，程序会**自动恢复真实定位**（不用再重启手机）。

> iPhone 需要 **iOS 17 及以上**。开始后请不要拔线、锁屏不影响。

---

## 3. 安卓手机怎么连（详细）

**需要准备**：数据线、安卓手机（Android 8 以上）。

1. **开 USB 调试**（只需一次）：
   `设置 → 关于手机 → 连续点 7 次「版本号」` 打开开发者选项 →
   `设置 → 系统 → 开发者选项 → USB 调试` 打开。
2. **插线**：手机弹「允许 USB 调试吗？」点 **允许**。
3. **装 App**：运行过 `一键安装.bat` 的话，App 已经自动装好了；
   如果没装，手机连着电脑再运行一次 `一键安装.bat` 即可（安装包在 `dist/fakegps-debug.apk`）。
4. **把 App 设为模拟位置应用**（关键一步）：
   `开发者选项 → 选择模拟位置信息应用 → 选 FakeGPS`。
5. **给权限**：打开一次 FakeGPS，授予「位置」权限（可以选「始终允许」）。
6. **检测**：界面顶部选「Android」→ 点「检测设备」，绿色即可开始。

> 安卓端不需要在手机上点「开始」，电脑会直接接管。

---

## 4. 三个页签怎么用

### 北邮本部 / 北邮沙河
- 打开就是标准 400 米跑道（已按卫星图对好位置和朝向）。
- **拖拽红色圆点**就能改路径；点地图空白处加一个点；右键红点删除一个点。
- 改完点「保存修改」，下次打开还是这条线；点「恢复默认」回到标准跑道。
- 跑的时候地图上的蓝点就是手机当前的模拟位置。

### 自定义路径
- **找位置**：搜索框输入地名回车（基于 OpenStreetMap），或点「定位我」。
- **标点**：在地图上点几下，把你想跑的地方圈出来（至少 2 个点）。
- **保存复用**：左边填名字 → 点「保存」→ 以后在「已保存」列表里点一下就能载入。
- **导入**：点「导入 KML / TXT」，可以把原来 iOSRealRun 的路线文件或 Google Earth 画的 KML 导进来。

---

## 5. 开始 / 停止 / 速度

- **中心速度**：平均速度。实际速度会在 ±10% 内平滑起伏（更像真人），位置会有 ±1.2 米的漂移。
- **无限循环**：一直绕圈跑，直到你点「停止」。
- **停止**：自动停止模拟并恢复真实定位。
- 跑起来以后也可以直接改速度，立刻生效。

---

## 6. 常见问题

| 现象 | 怎么办 |
| --- | --- |
| iPhone 检测不到 | 装 iTunes；手机解锁并点「信任」；换一根数据线（必须是数据线不是充电线） |
| iPhone 提示「未开启开发者模式」 | 设置 → 隐私与安全性 → 开发者模式，打开后重启手机 |
| iPhone 提示隧道失败 | 必须用「一键启动.bat」启动（管理员权限）；关掉 VPN/代理再试 |
| 安卓检测不到 | 打开 USB 调试并点允许；换数据线；手机厂商助手类软件可能占用，退出再试 |
| 安卓提示「装的是旧版 App」 | 重新运行 `一键安装.bat`（或用 Android Studio 编译 `android/` 工程后安装） |
| 停止后定位还没恢复 | 一般点「停止」就会恢复；实在不行重启手机 |
| 地图不显示 / 很慢 | 右上角切换底图（卫星 / OSM / 高德），确认网络正常 |
| 端口被占用 | `一键启动.bat --port 8799` |
| 想调扰动幅度 | 改 `config.yaml` 里的 `jitter_m`（位置，米）和 `speed_noise`（速度比例） |

---

## 7. 目录结构

```
一键安装.bat                   安装向导入口（选位置 → 全套装进去）
一键启动.bat                   源码直跑（开发用，普通使用不需要）
scripts/setup.ps1              安装向导的实现
server.py                      服务入口
config.yaml                    速度、扰动幅度、端口等配置
fakerun/                       后端
  ├─ drivers.py                iOS(隧道+DVT) / 安卓(adb 广播) 两种驱动，接口统一
  ├─ engine.py                 运行引擎：无限循环、实时统计、事件推送
  ├─ routes.py                 路线库：控制点 → Catmull-Rom 平滑轨迹；KML/GPX/TXT/JSON 导入导出
  ├─ walker.py                 按里程行走 + 位置随机扰动 + 速度随机扰动
  ├─ geo.py                    WGS-84 / GCJ-02 / BD-09 坐标转换
  ├─ tunnel.py / device.py     iOS 隧道子进程与设备检测
  └─ web.py                    接口 + 静态前端
web/                           前端（单页，Leaflet 已内置在 vendor/）
routes/                        路线库：bupt-main / bupt-shahe 预设 + 你保存的自定义路线
dist/fakegps-debug.apk         安卓 App 安装包（已把模拟定位服务导出，供电脑拉起）
android/                       dlut-FakeRun 原工程（改了 Manifest，代码未动）
tools/                         原 dlut-FakeRun 的轨迹生成器（track-picker.html + trackgen.js）
### 安装后的目录（你选的那个文件夹）

```
<安装位置>\
  启动.bat                 ← 双击启动（会自己申请管理员权限）
  server.py / fakerun / web / routes / dist / tools / scripts / tests
  venv\                    ← 独立的 Python 环境（不碰系统 Python）
  tools\platform-tools\   ← adb（下载失败时自动改用电脑里已有的 adb）
  config.yaml              ← 速度、扰动幅度、adb 路径等配置
```

桌面会多一个「FakeRun Hub」快捷方式，指向安装位置里的 `启动.bat`。
tests/test_core.py             核心逻辑自检
tests/android_e2e.py          安卓端到端自检（需要连一台开了 USB 调试的安卓设备）
```

---

## 8. 和原项目的关系

| 原项目 | 现在在哪 | 改了什么 |
| --- | --- | --- |
| iOSRealRun-cli-18 | `fakerun/drivers.py`（IosDriver） | 保留隧道 + DVT 注入方式；**退出时自动清除模拟定位**；坐标转换改为按路线声明坐标系（原来所有路线都按百度坐标转换）；抖动算法换成横向低频噪声；支持运行中调速 |
| dlut-FakeRun（App） | `android/` + `dist/fakegps-debug.apk` | 只改了 Manifest：把 `LocationMockService` 设为 `exported="true"`，让电脑能用 adb 拉起它；App 自身功能不变 |
| dlut-FakeRun（轨迹生成器） | `tools/` | 原样保留，网页工具还能单独用 |

两个原项目目录（`Desktop\iOSRealRun-cli-18` 等）**没有被改动**。

---

## 9. 高级：config.yaml

```yaml
run:
  speed: 3.0            # 中心速度 m/s
  dt:                   # 定位刷新间隔（秒）
    ios: 0.25
    android: 0.5
  jitter_m: 1.2         # 位置随机扰动幅度（米）
  speed_noise: 0.10     # 速度随机扰动（±10%）
  accuracy_m: 5.0       # 上报给安卓的定位精度
  altitude: 45.0        # 上报给安卓的海拔
adb: adb                # adb 路径（找不到时会自动用 tools/platform-tools/adb.exe）
```

---

## 10. 改了 android/ 代码之后重新编译

需要 JDK 17 + Android SDK（Android Studio 自带）：

```powershell
cd android
.\gradlew.bat assembleDebug
# 产物：app\build\outputs\apk\debug\app-debug.apk
```

或者直接用 Android Studio 打开 `android/` 目录 → Build → Build APK(s)。
---

## 11. 验证情况

| 验证项 | 方式 | 结果 |
| --- | --- | --- |
| 核心逻辑（坐标转换、样条、行走、扰动、引擎） | `python tests/test_core.py` | 全部通过 |
| 前端（三个页签、拖拽、保存、开始/停止、调速、底图切换、帮助） | 无头浏览器自动化 | 全部通过 |
| 安卓端到端（adb 拉起服务 → 广播注入 → 停止恢复） | `python tests/android_e2e.py`，Android 15 模拟器 | 8 秒收到 16 个定位点，停止后服务退出、测试定位提供者已移除 |
| 安装向导 | 在临时目录完整跑通一遍：选位置 → 复制程序 → 建独立 Python 环境 → adb → 生成启动器/桌面图标 → 给安卓设备装 App；安装后的程序能正常启动并提供界面 | 通过 |
| iOS 端 | 未做真机验证 | 需要 iPhone + 管理员权限；代码沿用原项目的隧道与 DVT 注入方式 |


---

## 12. 来源与授权

本仓库是在两个开源项目基础上合并、改造而成：

| 上游项目 | 作者 | 授权 | 在本仓库中的部分 |
| --- | --- | --- | --- |
| [iOSRealRun-cli-18](https://github.com/BiancoChiu/iOSRealRun-cli-18) | BiancoChiu | MPL-2.0 | `fakerun/` 里的 iOS 驱动、坐标转换、行走与抖动思路 |
| [dlut-FakeRun](https://github.com/LangQi99/dlut-FakeRun) | LangQi99 | **上游未声明授权** | `android/`（App 源码）、`dist/fakegps-debug.apk`（编译产物）、`tools/`（轨迹生成器） |

- 本仓库整体按 **MPL-2.0** 分发，授权全文见根目录 `LICENSE`。
- ⚠️ `android/`、`dist/`、`tools/` 来自上游未声明授权的项目。公开发布前请确认已获得作者许可；
  如果不方便公开，可以只保留本仓库自己的部分（`fakerun/`、`web/`、`scripts/`、`routes/`、`tests/`），
  并去掉安装向导里的安卓 App 安装步骤。
