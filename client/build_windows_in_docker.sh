#!/usr/bin/env bash
# 在 Docker 容器内用 Wine + Windows Python 交叉构建知屿 Windows one-folder exe。
# 不修改宿主机全局环境；所有 apt/pip 操作都发生在临时构建容器内。
#
# 用法（项目根目录，Git Bash / Linux）：
#   docker compose -f deploy/docker-compose.yml build app worker  # 先确保基础镜像存在
#   bash client/build_windows_in_docker.sh
#
# 产物：client/dist/知屿/知屿.exe、client/dist/知屿/settings.json、
#       client/dist/知屿-1.6.0-win64.zip

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${KNOWISLE_IMAGE:-knowisle-app:1.6.0}"
CONTAINER="${KNOWISLE_BUILD_CONTAINER:-knowisle-winbuild}"
WINPY=/opt/winpy
WINEPREFIX=/opt/wineprefix
WINEPY_Z='Z:\opt\winpy\python.exe'
WINE=/usr/lib/wine/wine64

# Git Bash 下避免把容器内路径转换为 Windows 路径
if [[ -n "${MSYSTEM:-}" ]]; then
  export MSYS_NO_PATHCONV=1
fi

docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" --user root \
  -v "$ROOT:/srv/knowisle" -w /srv/knowisle "$IMAGE" sleep infinity >/dev/null

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
}
# 构建失败时保留容器便于排查；成功时删除。
trap 'status=$?; if [[ $status -eq 0 ]]; then cleanup; else echo "构建失败，保留容器 $CONTAINER（docker exec -it $CONTAINER sh）" >&2; fi' EXIT

echo "[1/4] 安装 Wine"
docker exec "$CONTAINER" sh -c "apt-get update -qq && \
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    wine64 ca-certificates curl unzip >/tmp/winbuild-apt.log 2>&1"

echo "[2/4] 安装 Windows Python + PyInstaller + pywebview"
docker exec "$CONTAINER" sh -c "mkdir -p $WINPY && cd $WINPY && \
  curl -fsSLO https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip && \
  unzip -q -o python-3.12.10-embed-amd64.zip && \
  printf '%s\n' 'python312.zip' '.' 'Lib\\site-packages' 'import site' > python312._pth && \
  mkdir -p Lib/site-packages && \
  curl -fsSLO https://bootstrap.pypa.io/get-pip.py && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE '$WINEPY_Z' get-pip.py \
    --no-warn-script-location && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE '$WINEPY_Z' -m pip install \
    --no-warn-script-location setuptools wheel && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE '$WINEPY_Z' -m pip install \
    --no-warn-script-location --no-build-isolation pyinstaller==6.22.3 pywebview==6.2.1"

echo "[3/4] PyInstaller 构建"
docker exec "$CONTAINER" sh -c "cd /srv/knowisle/client && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE '$WINEPY_Z' -m PyInstaller \
    --noconfirm --clean --distpath dist --workpath /tmp/zhiyu-build zhiyu.spec && \
  rm -rf /srv/knowisle/client/build"

echo "[4/4] 自检并打包 zip"
docker exec "$CONTAINER" sh -c "cd /srv/knowisle/client/dist/知屿 && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE \
  'Z:\\srv\\knowisle\\client\\dist\\知屿\\知屿.exe' --version && \
  WINEDEBUG=-all WINEPREFIX=$WINEPREFIX $WINE \
  'Z:\\srv\\knowisle\\client\\dist\\知屿\\知屿.exe' --check"
docker exec -i "$CONTAINER" python - <<'PY'
import os
import zipfile

root = "/srv/knowisle/client/dist"
src = os.path.join(root, "知屿")
out = os.path.join(root, "知屿-1.6.0-win64.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
    for dirpath, _dirnames, filenames in os.walk(src):
        for filename in filenames:
            path = os.path.join(dirpath, filename)
            zf.write(path, os.path.relpath(path, root))
print(out)
PY
