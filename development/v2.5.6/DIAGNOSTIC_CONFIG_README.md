# 星黎小助手 v2.5.6 · 智能诊断与配置编辑

适用目标：Windows MO2 2.4.4 / Python 3.8 / PyQt5。两个入口均位于星黎主界面。功能参考 SkyrimAutoDiag v1.1.0（asmodding71 / Nexus #200679）的设计，采用独立 Python 实现，不包含其 C# 源码、Mutagen、图标、数据库或可执行文件。

## 智能诊断与解决方案

1. 选择最近 Crash Logger、NetScriptFramework、SKSE、Papyrus 等日志，或手动浏览/粘贴，填写症状。点击本地诊断：只读取当前 Profile 的 modlist.txt、plugins.txt、loadorder.txt 和所选日志；显示规则命中行、栈中出现的模块、当前档案记录及排查步骤。访问冲突不直接等同于空指针；出现在栈中的模块不是确定根因。
2. AI 为可选项。选择 DeepSeek、OpenAI 或自定义 OpenAI-compatible Chat Completions 服务；填写服务商实际提供的模型 ID、API Key。支持本机 localhost/127.0.0.1/::1 HTTP，其余地址必须 HTTPS。更改 API 地址会清除会话密钥。无需配置 Google。测试 API 会发送一条测试消息，可能产生费用。
3. 点击“预览并发送 AI 诊断”时才联网。审核完整待发送文本；默认尽力脱敏用户名、邮件和常见密钥，但不能保证识别全部隐私。可选 PNG/JPEG 截图（至多 4 MiB），只发送用户主动选择的原图，不进行 OCR 或图像脱敏，模型必须支持 image_url。密钥只在窗口会话使用，不写入配置、日志或报告。请求失败仍保留离线结果；不跨服务自动切换，不执行 AI 的建议或命令。
4. 解决方案查找：输入症状、插件名或 FormID，确认后只发送搜索词。尝试读取 r/skyrimmods 的公开搜索 JSON；网络、限流或服务策略可能导致失败，此时可手动打开浏览器搜索。真实帖子由 API 返回，不生成虚构引用。可以把问题转入本地/AI 诊断，复制或导出文本报告。没有直接执行 LOOT、xEdit、脚本、补丁或文件修复的能力。

## INI 与配置编辑器

自动发现当前 MO2 Profile 的 Skyrim.ini、SkyrimPrefs.ini、SkyrimCustom.ini，游戏文档、ENB 和 SKSE 配置（通过 MO2 VFS 解析实际物理路径），也可浏览当前实例 MOD 目录内的 .ini/.toml/.json/.cfg/.xml。显示实际路径；不会自动建立缺失文件。不能编辑其他 Profile、MO2 自身设置和 meta.ini。符号链接/重解析点拒绝处理。

选择编码并打开、搜索参数（查找下一个会跳转选中行）、修改后预览差异并确认。UTF-8/BOM 自动识别，旧 GB18030 或 Windows-1252 需显式选择。保存 UTF-8 无 BOM，保留原主要换行符；混合换行统一为主要换行符并在预览中提示。JSON/XML 做语法检查，INI/TOML/CFG 不做游戏级语义验证。XML 的非 UTF-8 声明需手动改正。单文件上限 2 MiB。

保存前完整备份原始字节，在 MO2 pluginDataPath/xingli_assistant/config_backups/<唯一ID>/original.bin 与 record.json 记录路径及前后 SHA256。外部修改冲突、无备份权限或校验失败会停止写入。临时文件与目标同目录原子替换，随后校验字节。没有自动删除备份；若需恢复，关闭游戏及相关程序，核对 record.json 的路径/哈希后将 original.bin 原样恢复。不要编辑游戏运行期间的配置；编辑内容可能影响整合包基准指纹和后续差异更新，需要时先恢复备份。

## 范围说明

本版为文本日志规则与当前档案事实 + 可选 AI / 社区查找，并非 SkyrimAutoDiag 的完整 Mutagen、BSA/DDS、Windows OCR、FormID override-chain 分析或自动补丁工具。AI 结果及社区建议需要人工验证。无需 .NET 或额外依赖，不附带 API 账号或模型，未调用真实付费服务验证。真实 MO2 与实际游戏环境仍需人工测试。
