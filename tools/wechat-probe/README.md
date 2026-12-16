# 微信定位与轨迹自测

这个独立微信小程序可以比较 iPhone 和安卓设备在前台收到的位置、画出的轨迹和估算距离。它不读取其他小程序的回调、记录或成绩。电脑端、安卓 APK 和学校小程序都无需安装此工具。

## 如何对照

1. 在微信开发者工具中导入本目录，选择自己有位置接口权限的 AppID。按微信开放类目要求开通相应接口并配置隐私说明。项目未附带 AppID。
2. 在两台手机上预览同一个版本。先关闭其他定位测试程序，开启系统定位，允许微信和本小程序使用位置。安卓 12 及以上可在系统的微信应用权限里核对是否允许精确位置。
3. 点击「获取一次位置」查看耗时与精度。再点「开始前台测试」，保持亮屏，两台手机一起在室外走一小段有转弯的路线。单次取点不加入轨迹。
4. 点击「停止」对比统计。离开前台也会停止。重新测试会清空前一条轨迹。「清空」会重置本页统计。请勿把开发者工具里的模拟结果当成真机观测。

## 看哪里

| 看到的现象 | 能确认的情况 |
| --- | --- |
| 单次成功，前台回调 0 次 | 本页的连续监听尚未收到点。查看启动状态、权限及最近一次定位错误码。静止时也可能没有新事件。 |
| 回调增加，坐标变化少 | 本页多次收到相同坐标。 |
| 坐标变化，但轨迹点少 | 查看微小位移、低精度、突跳和无效坐标各自略过了多少点。 |
| 轨迹和里程都增加 | 本页可以持续取点并按本页规则计程。其他小程序采用了哪些点仍需其维护方核对。 |

两个入口都请求 GCJ-02 坐标。页面显示的系统定位开关和微信权限由支持对应接口的客户端提供。微信的精确或模糊位置授权标志仅在 iOS 有效。安卓不使用该标志推断精度。每次取点优先读水平精度，缺失时读位置精度，均不可用时显示未知。

## 本页如何计程

以下参数用于自测，和学校的计程规则无关。测试时长和回调间隔按本页收到事件的时间计算。

- 首个有效点只标记起点。略过无效坐标、报告误差超过 50 米的点。精度未知的点仍可参与估算。
- 每次都从上一个计程点算球面距离。位移小于报告误差的一半时先不计入，门槛限制在 3 至 10 米，精度未知时用 3 米。这样连续的小步可以累积。
- 位移超过「10 米/秒 × 间隔秒数（最多 15 秒）+ 5 米」时先略过。超过 15 秒没有可用点就从下一个可用点另起一段，不连接中间的空白。静止漂移、转弯和稀疏采样仍会影响估算。
- 画布在本机绘制当前段最近 400 个有效点，蓝点是最新有效点。累计里程包含本次测试所有分段。本页只在内存暂存位置，不把经纬度写入日志、持久存储或发给外部地图服务。

在仓库根目录运行 `node tests/wechat_probe.test.js` 可检查模拟回调、画线、里程、断点和监听清理，无需 AppID。

## 官方文档

[单次定位](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.getLocation.html) · [前台定位](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.startLocationUpdate.html) · [位置变化](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.onLocationChange.html) · [持续定位错误](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.onLocationChangeError.html) · [微信定位授权](https://developers.weixin.qq.com/miniprogram/dev/api/base/system/wx.getAppAuthorizeSetting.html) · [安卓位置权限](https://developer.android.google.cn/develop/sensors-and-location/location/permissions/runtime)
