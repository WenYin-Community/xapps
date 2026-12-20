# AGENTS.md

单包打包仓库：为上游 xapp-project 五个应用（superlight、velocitty、unfold、
clockenstein、xepub）构建 deb / rpm，仅 amd64 与 arm64，每个项目每种格式只产出一个包（不分包）。
远程仓库 `origin` = https://github.com/WenYin-Community/xapps ，主分支 `main`。

## 目录

- `scripts/fetch.sh`：按 GitHub 最新 semver tag 下载上游 tar 到 `downloads/src/`（`downloads/` 已 gitignore，不提交）。上游：5 个应用 + `linuxmint/xapp`、`linuxmint/python-xapp`、`xapp-project/xapp-symbolic-icons`，以及固定 tag 的 `python-caldav/caldav` v1.3.9、`niccokunzmann/python-recurring-ical-events` v3.3.3、`pycalendar/x-wr-timezone` v1.0.1。支持 `TAG_SUPERLIGHT`/`TAG_VELOCITTY`/`TAG_UNFOLD`/`TAG_CLOCKENSTEIN`/`TAG_XEPUB` 覆盖。
- `scripts/build.sh <project> <deb|rpm> [amd64|arm64]`：宿主机入口，用 podman/docker 拉起容器（deb 用 `debian:13-slim`，rpm 用 `rockylinux:10`），挂载仓库到 `/repo`，输出到 `out/`（已 gitignore）。
- `scripts/in-container/setup-and-build.sh`：容器内安装构建/运行依赖（dnf 时启用 CRB + EPEL 10），调用 `build_package.py`。
- `scripts/in-container/build_package.py`：核心脚本，含 `PROJECTS` 依赖表、Meson 安装到暂存区、私有 payload 集成（python-xapp、xsi 图标、rpm libxapp、el10 缺失的 caldav 栈）、deb/rpm 组装与冒烟导入。
- `scripts/detect.py`：CI 检测上游最新 semver tag 与已有 Release（有资产的），输出构建矩阵与待发布项目；标签事件解析 `<项目>-v<上游>.<日期>`，定时/手动则取各上游最新 tag。
- `.github/workflows/build.yml`：`schedule`（每日 UTC 20:00 = 北京时间 04:00）、`workflow_dispatch`（项目/强制）、推送 `<项目>-v*` 标签触发。`detect` job 产出矩阵，`build` job 跑 2 格式 × 2 架构，`release` job 为每个项目单独创建 Release（标签 `<项目>-v<上游>.<日期>`，正文含格式/架构/文件/大小表）。
- `superlight/`、`velocitty/`、`unfold/`、`clockenstein/`、`xepub/`：空占位目录，实际构建在容器内进行。
- `README.md`：设计与基线说明。

## 版本与发布约定

- 版本号 = `<上游版本>.<打包日期>`（如 `1.0.11.20261219`）。CI 标签用 `<项目>-v<上游版本>.<日期>`（如 `superlight-v1.0.11.20261219`）；未设置 `BUILD_DATE` 时本地用 UTC 当天日期。目前仅产出 deb 与 rpm。
- deb/rpm 文件名均含该版本；不要再用 `1.0.0` 这类固定版本。
- 依赖声明在 `build_package.py` 顶部 `PROJECTS`（`deb_depends`、`deb_recommends`、`rpm_requires`、`rpm_recommends`，以及 `full_xapp`/`flat_layout`/`smoke_modules`），改依赖只动这里。
- 上游源码版本跟随 `fetch.sh` 取最新 tag，本地 `downloads/src/versions.txt` 记录。

## 包内集成设计（勿破坏）

基线仓库缺失以下依赖，由包私有目录提供，使各包可共存安装：
- `/usr/share/<project>/python/xapp/`：从 `python-xapp` 提取的 `util`、`threading`（deb 只放这两项与 `__init__.py`，rpm 放完整 `xapp/`）。
- `/usr/share/<project>/icons/hicolor/scalable/actions/xsi-*.svg`：xapp-symbolic-icons 图标。
- rpm 另放 `/usr/lib64/<project>/`（libxapp.so* 与 XApp-1.0.typelib）及私有 glib schema；superlight/unfold/clockenstein/xepub 的 rpm 需要它。
- 所有 `/usr/bin/*` 启动器都被移到 `/usr/share/<project>/bin/<name>`，原路径为包装脚本，负责设置 `PYTHONPATH`、`XDG_DATA_DIRS`（rpm 还设 `GI_TYPELIB_PATH`、`LD_LIBRARY_PATH`）。clockenstein 有 5 个启动器，均被包装。
- clockenstein 需要完整 `xapp`（含 `SettingsWidgets`），`full_xapp=True` 时 deb/rpm 都集成完整 python-xapp 3.0.7。
- clockenstein 的 rpm 额外集成 `caldav`、`recurring_ical_events`、`x_wr_timezone`（独立模块）到 `/usr/share/clockenstein/python/`。
- xepub 与 clockenstein 为扁平安装（无 Python 包），`smoke_import` 按 `smoke_modules` 与 `flat_layout` 校验。
- rpm 构建设置 `--undefine py_auto_byte_compile` 并清除 `__pycache__`，避免未打包文件报错；rpm 文件列表只声明私有目录（不能声明 `/usr`、`/usr/bin`、`/usr/lib64` 等公共目录，否则与 `filesystem` 包冲突）。
- **rpm 的 Python 模块迁移（关键修复）**：meson 会把应用装到 `site-packages`，导致 rpm 自动生成 `Requires: python(abi) = 3.12`（Fedora 等更高 Python 装不上）。rpm 路径下 `relocate_rpm_python_module()` 把模块移到 `/usr/share/<project>/python/`，由包装脚本的 `PYTHONPATH` 加载。改动此逻辑需确认生成的 rpm 无 `python(abi) =`。

## 构建与验证

```bash
./scripts/fetch.sh
./scripts/build.sh superlight deb amd64
./scripts/build.sh unfold rpm amd64
./scripts/build.sh clockenstein deb amd64
./scripts/build.sh xepub rpm amd64
python3 -m py_compile scripts/in-container/build_package.py scripts/detect.py
bash -n scripts/fetch.sh scripts/build.sh scripts/in-container/setup-and-build.sh
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/build.yml'))"
```

- `build_package.py` 构建后会对 deb/rpm 执行冒烟导入（`smoke_import`：前三者导入 `<project>.application`，clockenstein/xepub 按 `smoke_modules` 校验）。
- 本机 Fedora 45 可直接用 `rpmbuild` 检验 spec 依赖（`rpm -qpR` 无 `python(abi)`）；容器构建需代理时传 `HTTP_PROXY/HTTPS_PROXY`，apt 只认小写 `http_proxy/https_proxy`，`setup-and-build.sh` 已统一处理；容器网络默认 `host`（`CONTAINER_NETWORK` 可改）。
- 环境里无 sudo；容器/镜像用 rootless podman 管理，CI 用 docker。

## 其他注意

- 破坏性/外部操作先确认：删除 tag/Release、推送、触发 CI 必须主人明确同意；工作流只在标签或手动触发时跑（`main` push 不触发）。
- 不要执行 `podman rm -af` / `pkill -9 -f "podman …"` 这类全量清理；只操作自己创建的容器。
- GUI 无法在无显示环境验证，只验证到模块导入与 Gtk 初始化阶段。
- 发布前核对 Release 正文链接、资产数（每项目 4 包 + `SHA256SUMS.txt`）、五个项目齐全与版本号日期一致。
