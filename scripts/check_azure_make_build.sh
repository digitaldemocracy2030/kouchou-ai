#!/usr/bin/env bash
# Makefile の Azure 手順のうち、イメージのビルドを本物の docker で確かめる（#1369）。
#
#   scripts/check_azure_make_build.sh azure-build
#   scripts/check_azure_make_build.sh azure-fix-admin
#
# docker の身代わりを PATH の先頭に置き、build だけを本物に渡す。push と、コンテナの中の az は
# 実行しないので、Azure やレジストリにはつながない。ダミーの .env を作るので、.env がある場所では動かさない。
set -euo pipefail
cd "$(dirname "$0")/.."

target=${1:-}
case "$target" in
  azure-build) images="api public-viewer admin" ;;
  azure-fix-admin) images="admin" ;;
  *) echo "使い方: $0 azure-build|azure-fix-admin" >&2; exit 2 ;;
esac

for f in .env .env.azure; do
  if [ -e "$f" ]; then
    echo "$f があります。上書きしないように止めます。別の checkout で実行してください。" >&2
    exit 1
  fi
done

REAL_DOCKER=$(command -v docker)
export REAL_DOCKER
bin=$(mktemp -d)
trap 'rm -rf "$bin" .env .env-hashes' EXIT

cat > "$bin/docker" <<'SHIM'
#!/bin/sh
case "$1" in
  build) exec "$REAL_DOCKER" "$@" ;;
  # 標準出力は、Makefile が az の結果（ドメイン名）として読む
  run)
    case "$*" in
      *"containerapp show --name api "*) echo api.example.com ;;
      *"containerapp show --name public-viewer "*) echo viewer.example.com ;;
      *"az containerapp update --name admin "*) echo "[身代わり] az containerapp update" >&2 ;;
      *) echo "身代わりの docker が知らない run です: $*" >&2; exit 1 ;;
    esac ;;
  # 作っていないイメージを push しようとしたら、ここで失敗させる
  push) "$REAL_DOCKER" image inspect "$2" > /dev/null && echo "[身代わり] docker push $2" >&2 ;;
  *) echo "身代わりの docker が知らない呼び出しです: $*" >&2; exit 1 ;;
esac
SHIM
chmod +x "$bin/docker"

# .env.example の固定の鍵のままでは、Makefile がビルドの前に止める
sed -E \
  -e 's/^(NEXT_PUBLIC_)?ADMIN_API_KEY=.*/\1ADMIN_API_KEY=dummy-admin-key/' \
  -e 's/^REVALIDATE_SECRET=.*/REVALIDATE_SECRET=dummy-revalidate-secret/' \
  -e 's/^BASIC_AUTH_USERNAME=.*/BASIC_AUTH_USERNAME=dummy/' \
  -e 's/^BASIC_AUTH_PASSWORD=.*/BASIC_AUTH_PASSWORD=dummy-password/' \
  -e 's/^NEXT_PUBLIC_API_BASEPATH=.*/NEXT_PUBLIC_API_BASEPATH=https:\/\/api.example.com/' \
  .env.example > .env
printf '\nNEXT_PUBLIC_USE_AZURE=true\nAZURE_ACR_NAME=azuremakecheck\n' >> .env

PATH="$bin:$PATH" make "$target"

for name in $images; do
  "$REAL_DOCKER" image inspect "azuremakecheck.azurecr.io/$name:latest" > /dev/null
done

# admin は、どちらの手順でも同じ設定が入ったイメージになる
admin=azuremakecheck.azurecr.io/admin:latest
settings=$("$REAL_DOCKER" image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$admin")
for expected in NEXT_PUBLIC_API_BASEPATH=https://api.example.com NEXT_PUBLIC_USE_AZURE=true; do
  if ! grep -qxF "$expected" <<< "$settings"; then
    echo "admin のイメージに $expected が入っていません。" >&2
    exit 1
  fi
done
echo "OK: make $target のビルドが通りました（$images）"
