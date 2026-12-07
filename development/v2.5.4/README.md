# 星黎 MO2 小助手 v2.5.4

MO2 2.4.4 / PyQt5 / Python 3.8。用户已在真实 MO2 验收 v2.5.3 分隔符箭头修复，并于 2026-12-07 确认取得第三方修改和集成所需授权。授权声明由整合作者提供。

本版基于经验证的 v2.5.0 ZIP 和 v2.5.1 本地更新包安装源码。integration_overlay.zip 保存授权后的集成源文件及 GUI 测试，SHA256 由 build_release.py 固定；可解压阅读、审查全部第三方改版源码。原作者 PapaQuillish，MO2 Improved 1.1.5.0，原始发布页 https://www.nexusmods.com/skyrimspecialedition/mods/201313 。保留原始署名、许可条件和翻译贡献者信息。改动：Qt5 兼容、中文补译、集成加载、展开标识修复、设置界面及推荐默认值。

增强模块由 IPlugin 而非 IPluginTool 注册：不产生独立工具入口，但保留原 MO2 Improved 后台身份及原存储键。现有用户保存的显式设置不被强制改写。只在小助手中进入「MO2 增强设置」。原有上游自动更新及高风险功能隔离保持不变。需退出并移除独立版 mo2_improved，避免重复加载。

正式发布门槛：原本地更新、排序、版本依赖测试；构建 Windows 离线安装器；实际旧版更新器的 ZIP 校验与版本识别；Python 3.8/PyQt5 实际设置窗口、保存、搜索、默认配置测试（模拟 mobase 宿主）。真实 MO2 2.4.4 的新版 UI 人工测试仍有独立验收价值。

GitHub 发布时不改公告、MOD/整合包/排序档案清单。Gitee 镜像需要同步后，优先访问 Gitee 的旧客户端才能看到新版本。
