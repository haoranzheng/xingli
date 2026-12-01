# 星黎 MO2 小助手 v2.5.1 QA：MOD 与排序一键更新

作者准备一个只含目标 MOD 文件夹的 UpdatePayload（一级文件夹名称必须与 MO2 内部目录名称完全一致；无需复制未变化的文件），并从测试通过的作者 MO2 Profile 获取原始四个 TXT：modlist.txt、plugins.txt、loadorder.txt、lockedorder.txt。支持 Skyrim SE 星号启用格式；保持原生逆序 modlist，不要按显示顺序重新生成。

    python pack_update.py "D:/UpdatePayload" "D:/Xingli-Update.zip" --version 12.01 --profile "D:/MO2/profiles/Author"

无 --profile 参数生成兼容的普通 schema 1 MOD 更新包；带 --profile 生成 schema 2。空 payload 目录可用于仅排序更新。打包器自动排除 MOD 根 meta.ini、计算所有负载 SHA256；整个 ZIP 的 SHA256 可随网盘链接公布，内置哈希不是作者签名。

用户：选择 ZIP、核对目标当前 Profile、确认，离线组件启动后按提示正常退出所有 MO2。完成前不要打开 MO2 或游戏。完成弹窗后重新打开同一实例及 Profile，MOD 启用状态和左右顺序按作者文件加载。不执行 LOOT、不强制重新排序、不修改其他 Profile、存档、游戏根目录或稳定更新清单。普通包保持原来的在线安装流程，不自动启用新增 MOD。

排序包是完整作者排序而非增量排序：必须覆盖当前实例已有 MOD（包括用户额外 MOD），引用的 MOD/插件必须存在或由本包提供；作者应先提供适配的完整排序。若用户有额外 MOD/插件，拒绝覆盖并提示不匹配。新增 MOD 是否启用按作者 modlist 中的 + / - 决定。插件可用性在离线阶段按启用 MOD 根目录、游戏 Data 及 Overwrite 校验；不检查游戏内运行或 plugin master 依赖正确性。新分隔符须预先存在；不自动删除 MOD、废弃文件、执行 FOMOD 或安装 RAR/7z。

备份位置：mods 父目录 .xingli-local-updates-<mods目录名>/update-*/backup 与 profile-backup，journal.json 记录事务。先完成所有文件校验与预部署，再于 MO2 退出后替换 MOD 与四个排序文件。异常尝试整体回滚；断电/锁定/意外重新启动 MO2 导致无法回滚时保留 install.lock，退出 MO2 后人工检查备份、stage、journal 和现状。安装尚未结束时不要重启。仅接受受信任网盘更新包，不提供身份签名。

QA：CI 运行 test_local_update.py、test_local_order.py、Qt5/Qt6 模拟安装测试；PyInstaller 构建 Windows 离线组件，最终 ZIP 放 qa-build。真实 MO2 实例重启、排序持久化及游戏兼容性待人工验收；稳定版 v2.5.0 不变。
