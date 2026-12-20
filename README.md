# xapps 打包

为 [superlight](https://github.com/xapp-project/superlight)（系统监视器）、
[velocitty](https://github.com/xapp-project/velocitty)（终端）、
[unfold](https://github.com/xapp-project/unfold)（归档管理器）、
[clockenstein](https://github.com/xapp-project/clockenstein)（日历与闹钟）和
[xepub](https://github.com/xapp-project/xepub)（EPUB 阅读器）构建单文件包：
每个项目只生成一个 deb / 一个 rpm，不拆分包。

## 构建目标

| 格式 | 基线 | 依赖来源 |
|---|---|---|
| `.deb` | Debian 13+ | 系统包（`gir1.2-*`、`python3-*` 等） |
| `.rpm` | el10（Rocky 10 验证），亦可装于 Fedora | BaseOS / AppStream / CRB / EPEL 10 |

## 为什么包内集成了部分依赖

这些应用都是 Python + GTK/GObject-Introspection 应用，无法静态编译。基线仓库缺少：

- `xapp.util` / `xapp.threading`（Debian 的 `python3-xapp` 2.4.x 没有这两个模块；
  el10 完全没有 `python3-xapp`）——取自上游 `linuxmint/python-xapp` 最新 tag 3.0.7；
- `xapp-symbolic-icons`（Debian main、el10 仓库均无）——取自上游
  `xapp-project/xapp-symbolic-icons` 最新 tag 1.1.2 的图标；
- el10 缺失的 `caldav`、`recurring_ical_events`、`x_wr_timezone`（clockenstein 使用）——
  取自上游 `python-caldav/caldav` v1.3.9、`niccokunzmann/python-recurring-ical-events`
  v3.3.3、`pycalendar/x-wr-timezone` v1.0.1 源码，仅写入 clockenstein 的 rpm 私有目录；
- el10 的 `libxapp` C 库与 XApp typelib——取自上游 `linuxmint/xapp` 最新 tag 3.4.5，
  以 `-Dapp-lib-only=true` 构建。

这些文件不按系统公共路径安装，而是放在每个包私有的
`/usr/share/<项目>/`（rpm 的 libxapp 在 `/usr/lib64/<项目>/`）目录中，由包内启动
包装脚本在启动时设置 `PYTHONPATH`、`XDG_DATA_DIRS`（以及 el10 的
`GI_TYPELIB_PATH`/`LD_LIBRARY_PATH`）。这样五个包能共存安装，互不占用相同路径。

## 快速开始

```bash
# 1) 下载上游最新 tag 源码包到 downloads/src/（幂等，已存在则跳过）
./scripts/fetch.sh

# 2) 在容器内构建（自动选择 podman 或 docker；只需要构建单个组合时用这个）
./scripts/build.sh superlight deb amd64
./scripts/build.sh superlight rpm amd64

# 3) 产物位于 out/
ls out/
```

参数：`scripts/build.sh <superlight|velocitty|unfold|clockenstein|xepub> <deb|rpm> [amd64|arm64]`

细节：

- 版本号统一为 `<上游版本>.<打包日期>`（如 `1.0.11.20261219`）；标签使用 `<项目>-v<上游版本>.<打包日期>`（如 `superlight-v1.0.11.20261219`）；
- deb 在 `debian:13-slim` 容器中用 `dpkg-deb` 组装为单包；
- rpm 在 `rockylinux:10`（启用 CRB、EPEL 10）容器中上游依赖从 tag 源码构建、
  Meson 安装到暂存区，再由 rpmbuild 打包；构建时把纯 Python 应用模块从
  `site-packages` 移至 `/usr/share/<项目>/python/`，避免 rpm 自动生成
  `Requires: python(abi) = 3.xx` 的 Python 小版本固定依赖（因此可在 Fedora 等更高 Python 版本安装）；
- 本机只验证过 amd64；arm64 由 GitHub Actions 在原生 arm64 runner 上构建。

## GitHub Actions

`.github/workflows/build.yml`：

- **每日 04:00（Asia/Shanghai，cron `0 20 * * *` UTC）** 自动运行 `scripts/detect.py`，
  检查五个上游仓库的最新 semver tag；若某项目该版本尚无独立 Release，则为该项目
  构建 2 格式 × 2 架构（4 个产物）；无新版本则跳过；
- 每个项目各自创建独立 Release，标签为 `<项目>-v<上游版本>.<打包日期>`
  （如 `superlight-v1.0.11.20261219`），正文列出该软件 4 个产物的格式/架构/下载链接；
- 支持手动触发 `workflow_dispatch`（可选项目 `all/superlight/velocitty/unfold/clockenstein/xepub`
  与是否强制重建），以及推送 `superlight-v*`、`velocitty-v*`、`unfold-v*`、
  `clockenstein-v*`、`xepub-v*` 标签立即构建该软件。

## 本地验证记录（amd64）

- deb：在 Debian 13 容器中依次安装包成功（`dpkg -l` 均为 `ii`）， 且通过
  包装脚本环境导入应用模块成功，启动脚本在无显示环境下能到达 Gtk 初始化；
- rpm：在 Rocky 10 容器中三包共存安装成功，导入与启动脚本验证通过。

## 目录结构

```
scripts/
  fetch.sh                    # 按最新 semver tag 下载上游 tar 到 downloads/src/
  build.sh                    # 宿主机入口：按项目/格式/架构拉起构建容器
  in-container/
    setup-and-build.sh        # 容器内安装构建与运行依赖
    build_package.py          # 核心：Meson 安装、依赖集成、deb/rpm 组装、冒烟验证
downloads/                    # 下载的源码（.gitignore，不入库）
out/                          # 构建产物（.gitignore，不入库）
superlight/ velocitty/ unfold/  # 预留的每项目目录
.github/workflows/build.yml   # CI 矩阵构建（20 组合）
```

## 注意

- deb/rpm 请按上表基线使用；
- unfold 需要外部命令 `7z`：deb 依赖 `7zip`，rpm 依赖 EPEL 的 `7zip`；
- clockenstein 的 deb 依赖系统 `python3-caldav` 等包（Debian 13 齐全）；rpm 因 el10 缺少
  caldav 等包，已在包内私有目录集成；
- 安装多个单包时，包内私有的 xapp 依赖互不冲突，可正常共存；
- 依赖声明已按源码实际导入补齐：velocitty 增加 `gir1.2-graphene-1.0` / `graphene`，
  superlight 增加 `flatpak` 推荐项；各项目的 `gir1.2-pango-1.0`、`Graphene`、
  `PangoCairo` typelib 可由已声明的 `gir1.2-gtk-*` / `gtk*` 传递依赖带入。
