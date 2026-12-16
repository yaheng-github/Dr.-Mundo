"""FakeRun Hub —— 把 dlut-FakeRun(Android) 与 iOSRealRun-cli(iOS) 合并后的统一模拟跑步工具。

模块划分：
    config   配置（config.yaml + 默认值）
    geo      坐标系转换 / 测距
    routes   路线库（KML / GPX / JSON / 旧版 TXT 互转）
    walker   沿路线行走的插值 + 抖动
    device   iOS 设备检测
    tunnel   pymobiledevice3 隧道子进程
    engine   运行引擎（状态机 + 统计）
    events   事件总线（给 SSE 用）
    web      FastAPI 接口 + 静态前端
"""

__version__ = "1.0.5"
