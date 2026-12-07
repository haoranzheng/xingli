# 星黎 MO2 小助手 v2.5.1 QA：单一网盘更新包

所有 MOD 文件均通过作者发布的单个 ZIP 分发。GitHub/Gitee 只保留小助手自身更新和公告机制；不新增 MOD 网络下载服务。只接受最终 MO2 MOD 文件，不运行 FOMOD、不安装 RAR/7z，不修改游戏根目录、存档或其他 Profile。

## 推荐：版本化更新包（schema 3）

准备三个独立位置：
- baseline：上一版已验收的 MOD 目录快照（需要更新的已有 MOD；一级名称与 MO2 一致）。
- payload：新版文件（merge 放本次覆盖文件；replace/delta 放完整新版 MOD；一级名称与计划一致）。
- update-plan.json：复制 update-plan.example.json 并填写真实 MOD ID、目录名、目标版本、旧版版本和依赖。稳定 ID 不随版本变化，不支持自动重命名目录。新增 MOD 的 base_version 为 null 且必须使用 replace。依赖 requires 为其他稳定 ID 到精确版本的映射。

    python pack_update.py "D:/UpdatePayload" "D:/Xingli-Update.zip" --version 12.07 --plan "D:/update-plan.json" --baseline "D:/PreviousMods" --profile "D:/MO2/profiles/Author"

不更新排序可省略 --profile；没有已有 MOD 时可省略 --baseline。计划及旧版文件指纹自动写入 ZIP，不需要另行上传。示例计划仅演示格式，不能直接用于正式整合包；必须以实际版本、文件夹、依赖为准。命令会输出整个 ZIP 的 SHA256；发布时可同时公布哈希。内部 SHA256 只校验完整性，不是作者签名。

| mode | payload 组织 | 安装 |
| --- | --- | --- |
| merge | 要覆盖的文件 | 保留未声明旧文件，自动省略与基线相同的文件 |
| replace | 完整新版目录 | 完整替换 MOD，保留 MO2 根 meta.ini，旧目录完整备份 |
| delta | 完整新版目录 | 比较新旧哈希，只打包变化文件和明确废弃文件清单，校验后同步 |

delta 不支持文件/目录类型转换或大小写重命名；使用 replace。目录指纹以所有普通文件的相对路径、大小、SHA256 为准，忽略根 meta.ini 及空目录。作者必须保存精确旧版快照；用户目录存在个性化文件修改时默认拒绝，不猜测基线版本。每个 MOD 一包支持一个源版本。没有第三方版本 API 或自定义文件合并。

## 用户安装

从网盘下载 ZIP，在小助手选择「本地更新包安装」，勾选想更新的 MOD，查看版本、模式及删除数量，排序默认关闭。版本化包一律在正常退出所有 MO2 后执行，完成后重新打开同一实例。新增 MOD 不自动启用，除非选择并通过作者完整排序验证。用户未选中的 MOD 不会被写入。必要依赖必须同批选中或已经在版本库登记且实际文件相符；更新已登记的依赖可能影响已登记的反向依赖，插件会阻止不兼容组合，不自动安装依赖。不会推断未登记第三方 MOD 的依赖。没有 LOOT 或插件 master 的游戏级验证。

首次更新按旧版精确文件指纹识别；安装成功后在当前 mods 父目录 .xingli-local-updates-<mods目录名>/versions.json 登记每个稳定 ID、目标版本、最终文件指纹和依赖。MO2 自有 meta.ini 不被覆盖，版本库独立于 Nexus 版本字段。旧 schema 1/2 包仍可安装未登记 MOD，但不能覆盖已登记的 MOD。每个新版本包会在离线阶段核验所有选中旧版与目标指纹；有额外自定义文件时拒绝替换（非强制模式）。

## 可选作者排序

--profile 指向已验收的 MO2 Profile，必须包含 modlist.txt、plugins.txt、loadorder.txt、lockedorder.txt 四份原生 TXT。保留原始字节（modlist 为 MO2 原生逆序；Skyrim SE 星号启用格式）。用户可只更新部分 MOD、只更新排序，或同时更新。若作者排序引用缺失 MOD/插件或未包含用户额外 MOD/插件，则拒绝应用作者排序；用户可取消勾选后选择性更新 MOD。新分隔符须预先存在，不自动合并自定义排序。

## 备份与失败恢复

每个事务先校验和准备所有 MOD，再部署，最后提交版本库；排序选择时与同一事务提交。备份位于 mods 父目录 .xingli-local-updates-<mods目录名>/update-*/backup、profile-backup、versions-before.json/versions-after.json 及 journal.json。安装期间出现故障尝试一起回滚 MOD、排序和版本数据库；如果断电、文件锁或 MO2 被提前重新打开导致不能安全恢复，保留 install.lock 并拒绝再次安装，需要退出后人工检查备份和日志。暂未提供成功安装后的图形化版本回退中心。不要单独恢复 MOD 而忽略版本数据库；恢复后需重新校验。备份占用额外磁盘空间，暂不自动清理。

## 兼容旧包

不带 --plan 继续支持旧的增量 ZIP 格式；可带 --profile。作者不应对已经纳入版本库的 MOD 再发布无版本策略包。仅排序可用旧格式的空 payload 目录加 --profile。真实 MO2 实例与游戏仍需人工验收，稳定版保持 v2.5.0。
