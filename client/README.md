# 知屿桌面客户端（pywebview 薄壳）

壳只负责窗口与加载服务端页面，业务逻辑全在服务端（§6.4 / §15.2.1）。
`settings.json` 配置服务端地址与窗口尺寸，打包后仍可手工编辑（与 exe 同级）。

## 服务端契约（v1.6，以此为准）

| 项 | 值 |
| --- | --- |
| 演示入口（`server_url` 默认值） | `http://localhost:8080`（nginx → app:8000） |
| 健康检查 | `GET /healthz` → `{"status":"ok"}`（判活用；客户端壳自身不做健康检查） |
| 调试直连 | `http://127.0.0.1:8000`（不经 nginx，仅本机） |
| 登录页 | `/login` |
| AI 问答页 | `/library/chat` |
| 渲染依赖 | Windows 上 pywebview 默认使用 Edge WebView2 Runtime（缺失见文末 FAQ） |

## 本地运行（开发）

```bash
pip install pywebview
python client/main.py
```

## 一键打包（v1.6 实际产物，严格在 Docker 容器内）

v1.6 已使用 **Docker (`knowisle-app:1.6.0`) + Wine + Windows Python 3.12.10 + PyInstaller 6.22.3** 交叉构建 one-folder
Windows 应用，未在宿主机安装任何全局包。最终产物：

- `client/dist/知屿/知屿.exe`（PE32+ x86-64 GUI，4,433,574 字节 / 约 4.2 MiB）
- 同级 `settings.json`（可直接编辑 `server_url`）与 PyInstaller 运行库（整包 `23,644,994` 字节 / 约 22.5 MiB）
- 压缩包 `client/dist/知屿-1.6.0-win64.zip`（11,388,748 字节 / 约 10.9 MiB）

校验（本次构建）：

- `知屿.exe` SHA-256：`c960815cd34549ab45d708c2f467a6c91c11b1caf27fd0cf18818cc0e099188b`
- `知屿-1.6.0-win64.zip` SHA-256：`0e3cca8856e53a80ad6e67a7783fc6f31247ee237b3dc01ad52027b82dc3212a`

> 客户端是联网薄壳，不是自带服务端的单文件程序；运行前必须先启动 Docker Compose 服务端。

### 1. 构建容器（Wine + Windows Python，一次性）

脚本 `client/build_windows_in_docker.sh` 会在临时 Docker 容器内安装 `wine64`、下载
Windows Python 3.12.10 embeddable、安装 PyInstaller 6.22.3 + pywebview 6.2.1，然后构建并自检；
不会在宿主机安装任何全局包。

```bash
# 先确保服务端基础镜像已构建
docker compose -f deploy/docker-compose.yml build app worker

# 在项目根目录执行（Git Bash / Linux 均可）
bash client/build_windows_in_docker.sh
```

脚本内的关键路径：

- 构建容器：`knowisle-winbuild`（成功后自动删除；失败时保留供排查）
- Windows Python：`/opt/winpy`，Wine 前缀：`/opt/wineprefix`
- 产物：`client/dist/知屿/` 与 `client/dist/知屿-1.6.0-win64.zip`

### 2. 产物结构

`zhiyu.spec` 使用 `contents_directory="."`，因此 `settings.json` 与 `知屿.exe` 同级
（便于打包后修改服务器地址），并写入 `client/version_info.txt` 的 1.6.0 版本资源（使用重构后的「叠影琉璃书屿」新图标 `client/assets/icon.ico`）。

### 3. 自检（容器内可无 GUI 验证）

脚本第 4 步会在构建容器内先后执行 `知屿.exe --version`（输出 `知屿 KnowIsle 1.6.0`）与 `知屿.exe --check`（输出 JSON：版本、settings 路径、`pywebview: ok`、`server_url`/窗口尺寸）并以 0 退出。
如需手工复验，把脚本临时改为保留容器（注释 `trap` 清理），再执行：

```bash
docker exec knowisle-winbuild sh -c "cd /srv/knowisle/client/dist/知屿 && \
  WINEDEBUG=-all WINEPREFIX=/opt/wineprefix /usr/lib/wine/wine64 \
  'Z:\srv\knowisle\client\dist\知屿\知屿.exe' --check"
```

真实窗口运行需在 Windows 桌面（WebView2）验证。

### 4. 可选：NSIS 安装包

`client/installer/knowisle.nsi` 已同步 1.6.0；当前构建容器未安装 NSIS，未生成安装包。
如需安装包，在容器内安装 `nsis` 后执行 `makensis client/installer/knowisle.nsi`，产物为
`client/installer/knowisle-setup-1.6.0.exe`。

## 答辩机验证清单

1. 服务端就绪：在 `deploy/` 下 `docker compose up -d`，然后
   `curl http://localhost:8080/healthz` 返回 `{"status":"ok"}`。
2. 解压 `知屿-1.6.0-win64.zip`，保持 `知屿.exe` 与同目录运行库、`settings.json` 完整。
3. 双击 `知屿.exe` → 打开登录页 `/login`，用演示账号登录成功。
4. 进入 AI 问答页 `/library/chat`，发起一次提问并得到响应（需有效模型 Key）。
5. 关闭后重新启动一次客户端，确认无环境残留问题。
6.（可选）安装 NSIS 安装包后从开始菜单启动，重复步骤 3~5。

## 常见问题（FAQ）

- **窗口白屏 / 提示 WebView2 缺失**：安装包已自动检测并引导打开微软官方下载页
  （<https://go.microsoft.com/fwlink/p/?LinkId=2124703>）；也可手动搜索安装
  “Microsoft Edge WebView2 Runtime 常青版引导程序”，装完重开客户端即可。
- **壳异常（崩溃/白屏）时的兜底**：直接用浏览器访问 `http://localhost:8080`，
  业务全在服务端，演示功能无差异，不中断答辩。
- **8080 端口被占用**：改 `deploy/docker-compose.yml` 中 nginx 的 `8080:80` 映射，
  并同步修改 `settings.json` 的 `server_url`（打包后是 exe 同级的那份）。
- **想绕过 nginx 排障**：把 `settings.json` 的 `server_url` 临时改为
  `http://127.0.0.1:8000`（app 直连调试口，仅本机），定位问题后改回 8080。
