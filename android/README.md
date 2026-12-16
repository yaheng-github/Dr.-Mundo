# dlut-FakeRun

内置了 dlut 的操场路径 可以模拟校园跑 随时更改速度

> [!CAUTION]
> 本项目仅供娱乐，请合理使用。

## 使用方式

- **真机环境：**

  - 推荐 Android 11 及以上，无需 root
  - 1. 启用 `开发者选项`
  - 2. 在 `选择位置模拟信息应用` 中选择该应用
  - 3. 点击开始直接运行模拟
  - 推荐使用 `悬浮窗`方式前台运行，后台运行可能会不稳定。
  - 支持 `小米运动健康`、`华为运动健康`等，**但不支持 `Keep`**。

- **模拟器环境：**

  - 推荐使用 `BlueStacks 5 China`，选择 Android 11 系统。
  - 主流模拟器 **无需配置** 点击开始直接运行模拟
  - 支持 `Keep`、`小米运动健康`等运动健康 App。

## 自定义路径

[https://github.com/LangQi99/dlut-FakeRun/blob/main/app/src/main/res/raw/three_km.kml](https://github.com/LangQi99/dlut-FakeRun/blob/main/app/src/main/res/raw/three_km.kml) 可以参考此文件 在 `google earth` 中自行绘制你自己需要的路径

后续可能会考虑更方便的方式

<p align="center">
  <img src="image/README/1763449725545.png" alt="1763449725545" width="45%" style="display:inline-block; vertical-align:top;"/>
  <img src="image/README/1763449799016.png" alt="1763449799016" width="45%" style="display:inline-block; vertical-align:top;"/>
</p>

---

## PC 控制模式（FakeRun Hub 使用）

本目录的工程在 FakeRun Hub 里作为"安卓端"使用：电脑通过 adb 拉起 `LocationMockService`，
再用 `am broadcast` 把点位逐个发给它。为了让 adb 能启动这个服务，Manifest 里把它改成了
`android:exported="true"`（原工程是 `false`）。

在电脑上跑起来之前，手机需要：

1. 用 Android Studio 打开本目录，编译并安装到手机（需要 JDK + Android SDK）
2. 打开「开发者选项 → 选择模拟位置信息应用」，选 FakeGPS
3. 给 App 授予定位权限

App 自己的界面功能不变；电脑端控制时不需要在手机上点「开始」。