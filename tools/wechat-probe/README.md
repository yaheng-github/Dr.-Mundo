# 微信前台定位回调自测

此目录是独立的微信小程序示例。使用自己的测试 AppID，按微信开放类目要求开通位置接口并配置隐私说明。无需修改学校小程序。普通用户安装电脑端和 APK 时可以忽略此目录。

在微信开发者工具中导入本目录，使用有权限的 AppID 真机预览。相同版本在 Android 和 iOS 上分别测试，先用真实位置作对照。点击「获取一次位置」记录耗时与精度，再点「开始前台监听」查看回调数、变化次数及相邻间隔。不要用开发者工具的模拟位置推断真机表现。前台监听在离开页面时自动结束。

两个入口均使用 GCJ-02。页面只在内存中暂存上一个点以判断有无变化，不记录、上传或导出经纬度。回调间隔根据页面收到事件的时间计算。坐标漂移也会计入变化次数。该项目只能观察自己收到的数据，无法证明另一小程序选用了相同的接口或底层定位服务。

- [单次定位](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.getLocation.html)
- [前台定位](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.startLocationUpdate.html)
- [位置变化事件](https://developers.weixin.qq.com/miniprogram/dev/api/location/wx.onLocationChange.html)
- [地图组件](https://developers.weixin.qq.com/miniprogram/dev/component/map.html)
