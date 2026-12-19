# xapps 打包

为 [superlight](https://github.com/xapp-project/superlight)（系统监视器）、
[velocitty](https://github.com/xapp-project/velocitty)（终端）和
[unfold](https://github.com/xapp-project/unfold)（归档管理器）构建单文件包：
每个项目只生成一个 deb / 一个 rpm / 一个 AppImage，不拆分包。

## 构建目标

| 格式 | 基线 | 依赖来源 |
|---|---|---|
| `.deb` | Debian 13+ | 系统包（`gir1.2-*`、`python3-*` 等） |
| `.rpm` | el10（Rocky 10 验证） | BaseOS / AppStream / CRB / EPEL 10 |
| `.AppImage` | Debian 13 构建，glibc 2.41 | 运行时全部打包进 AppDir |

## 为什么包内集成了部分依赖

三者都是 Python + GTK/GObject-Introspection 应用，无法静态编译。基线仓库缺少：

- `xapp.util` / `xapp.threading`（Debian 的 `python3-xapp` 2.4.x 没有这两个模块；
  el10 完全没有 `python3-xapp`）——取自上游 `linuxmint/python-xapp` 最新 tag 3.0.7；
- `xapp-symbolic-icons`（Debian main、el10 仓库均无）——取自上游
  `xapp-project/xapp-symbolic-icons` 最新 tag 1.1.2 的图标；
- el10 的 `libxapp` C 库与 XApp typelib——取自上游 `linuxmint/xapp` 最新 tag 3.4.5，
  以 `-Dapp-lib-only=true` 构建。

这些文件不按系统公共路径安装，而是放在每个包私有的
`/usr/share/<项目>/`（rpm 的 libxapp 在 `/usr/lib64/<项目>/`）目录中，由包内启动
包装脚本在启动时设置 `PYTHONPATH`、`XDG_DATA_DIRS`（以及 el10 的
`GI_TYPELIB_PATH`/`LD_LIBRARY_PATH`）。这样三个包能共存安装，互不占用相同路径。

## 快速开始

```bash
# 1) 下载上游最新 tag 源码包到 downloads/src/（幂等，已存在则跳过）
./scripts/fetch.sh

# 2) 在容器内构建（自动选择 podman 或 docker；只需要构建单个组合时用这个）
./scripts/build.sh superlight deb amd64
./scripts/build.sh superlight rpm amd64
./scripts/build.sh superlight appimage amd64

# 3) 产物位于 out/
ls out/
```

参数：`scripts/build.sh <superlight|velocitty|unfold> <deb|rpm|appimage> [amd64|arm64]`

细节：

- deb 在 `debian:13-slim` 容器中用 `dpkg-deb` 组装为单包；
- rpm 在 `rockylinux:10`（启用 CRB、EPEL 10）容器中上游依赖从 tag 源码构建、
  Meson 安装到暂存区，再由 rpmbuild 打包；
- AppImage 在 `debian:13-slim` 容器中组装 AppDir：apt 下载运行时依赖闭包、
  应用本体与图标覆盖其上，设置 Python/GI/GSettings/pixbuf 环境后由
  `appimagetool` 打包，并在解压后实际导入应用模块做冒烟验证；
- 本机只验证过 amd64；arm64 由 GitHub Actions 在原生 arm64 runner 上构建。

## GitHub Actions

`.github/workflows/build.yml` 在手动触发或 push 时构建全部 18 个组合
（3 项目 × 3 格式 × amd64/arm64），产物以 artifact 上传；推送 `v*` tag 时
自动创建 GitHub Release 并附上全部产物。

## 本地验证记录（amd64）

- deb：在 Debian 13 容器中依次安装三个包成功（`dpkg -l` 均为 `ii`）， 且通过
  包装脚本环境导入三个应用模块成功，启动脚本在无显示环境下能到达 Gtk 初始化；
- rpm：在 Rocky 10 容器中三包共存安装成功，导入与启动脚本验证通过；
- AppImage：构建后解压并实际导入应用成功。

## 目录结构

```
scripts/
  fetch.sh                    # 按最新 semver tag 下载上游 tar 到 downloads/src/
  build.sh                    # 宿主机入口：按项目/格式/架构拉起构建容器
  in-container/
    setup-and-build.sh        # 容器内安装构建与运行依赖
    build_package.py          # 核心：Meson 安装、依赖集成、deb/rpm/AppImage 组装、冒烟验证
downloads/                    # 下载的源码与工具（.gitignore，不入库）
out/                          # 构建产物（.gitignore，不入库）
superlight/ velocitty/ unfold/  # 预留的每项目目录
.github/workflows/build.yml   # CI 矩阵构建（18 组合）
```

## 注意

- AppImage 基线 glibc 为 Debian 13 的 2.41，请在不低于该版本的系统上运行；
  deb/rpm 请按上表基线使用；
- unfold 需要外部命令 `7z`：deb 依赖 `7zip`，rpm 依赖 EPEL 的 `7zip`，
  AppImage 内已打包；
- 安装多个单包时，包内私有的 xapp 依赖互不冲突，可正常共存。
