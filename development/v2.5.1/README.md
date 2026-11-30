# 星黎 MO2 小助手 v2.5.1：本地更新包（QA）

## 作者制作
需要 Python 3.8+；无第三方依赖。将最终已安装的 MOD 文件（不是 FOMOD 安装包）放入独立目录，每个一级文件夹的名称必须与用户 MO2 左侧目标 MOD 文件夹名称完全一致。例如：

    UpdatePayload/
      Community Shaders/
        SKSE/Plugins/CommunityShaders.dll
      My New Mod/
        meshes/example.nif

只复制实际需更新的文件。打包器自动排除 MOD 根目录 meta.ini。不要放游戏根目录文件、profiles、存档或整包 mods 外壳。执行：

    python development/v2.5.1/pack_update.py "D:/UpdatePayload" "D:/Xingli-11.24.zip" --version 11.24

将生成的 ZIP 上传百度/夸克网盘；可同时公布命令输出的整个 ZIP 的 SHA256。内置文件 SHA256 用于完整性检查，不代表作者身份签名。

## 用户安装
安装 v2.5.1 测试版小助手后，关闭游戏及其他安装器，打开「本地更新包安装」，选择下载的 ZIP，核对版本及目标列表，确认安装。已有 MOD 仅覆盖包内文件，其他文件和 meta.ini 保留；新增 MOD 自动进入当前实例 mods 目录，刷新 MO2 后可手动启用。不自动修改左侧优先级、右侧插件启用/排序、档案、游戏根目录或小助手版本清单。不支持自动删除旧文件、FOMOD 选项、多卷压缩或 RAR/7z。

## 备份与恢复
更新先完整复制相关现有 MOD 到同卷临时目录并校验全部负载；确认全部有效后才移动原 MOD 到备份目录，再部署新目录。备份在 mods 父目录下 .xingli-local-updates-<mods目录名>/update-*/backup。成功后保留原目录和 journal.json。异常会尝试整体回滚。如果断电或文件锁导致回滚失败，install.lock 会保留以阻止再次安装；退出 MO2，检查 journal.json、stage、backup 和真实 mods 目录，先另行备份现状，再将原 MOD 从 backup 移回（不要覆盖未确认的现有目录）。不能保证断电后的自动恢复。不要在安装过程中操作 MOD 文件或启动游戏。

## QA
    python development/v2.5.1/test_local_update.py
    python development/v2.5.1/build_release.py

构建使用固定 SHA256 的 v2.5.0 ZIP，产物位于 qa-build/，不修改 update/latest.json。真实 Windows MO2 安装、刷新及启用状态需要人工验收后再发布到稳定通道。
