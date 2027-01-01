#!/bin/sh
# =====================================================================
# agh-report - Installer
#
# Copyright (c) 2026 Seraph3000
# https://github.com/seraph3000/agh-report
# =====================================================================
#
# agh-report を入れる・入れ替える。root で動かす / Install or upgrade. Run as root
#   sh install.sh             プログラムだけ入れ替える。設定がなければ見本を置く
#   sh install.sh 設定の場所   その中の設定・言葉・呼び名を /etc/agh-report に入れる
# AdGuard Home とファイアウォールの設定、これまでの記録には触らない
set -eu
PROG=/opt/agh-report
CONF=/etc/agh-report
MINE=${1:-}
[ -z "$MINE" ] || MINE=$(cd "$MINE" && pwd)
cd "$(dirname "$0")"

[ "$(id -u)" = 0 ] || { echo "root で動かしてください / run as root" >&2; exit 1; }
if [ -n "$MINE" ] && [ ! -f "$MINE/agh-report.conf" ]; then
    echo "$MINE/agh-report.conf がありません / not found" >&2; exit 1
fi
PY=
for p in /usr/bin/python3 /usr/libexec/platform-python /usr/local/bin/python3; do
    if [ -x "$p" ] && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 6))'; then PY=$p; break; fi
done
[ -n "$PY" ] || { echo "Python 3.6 以降が見つかりません / Python 3.6+ not found" >&2; exit 1; }

umask 022
mkdir -p $PROG/lang $PROG/labels $PROG/tools $CONF/lang $CONF/labels
cp agh-report.py $PROG/
cp lang/*.json $PROG/lang/
cp labels/*.json $PROG/labels/
cp tools/*.py $PROG/tools/
put() {     # 中身の違うファイルを上書きする時は、前のものを .bak に残す
    if [ -f "$2" ] && ! cmp -s "$1" "$2"; then cp "$2" "$2.bak"; echo "backup:  $2.bak"; fi
    cp "$1" "$2"
}
if [ -n "$MINE" ]; then
    put "$MINE/agh-report.conf" $CONF/agh-report.conf
    for d in lang labels; do
        for f in "$MINE/$d"/*.json; do [ ! -f "$f" ] || put "$f" "$CONF/$d/$(basename "$f")"; done
    done
elif [ ! -f $CONF/agh-report.conf ]; then
    cp agh-report.conf.example $CONF/agh-report.conf
fi
chmod -R a+rX $PROG $CONF
for u in agh-report.service agh-report.timer agh-report-web.service; do
    sed "s|@PYTHON@|$PY|" systemd/$u > /etc/systemd/system/$u
done
systemctl daemon-reload

echo "Python:  $PY"
echo "Program: $PROG"
echo "Config:  $CONF/agh-report.conf"
echo
echo "設定を確かめてから / Check the config, then:"
echo "  systemctl start agh-report.service && journalctl -u agh-report.service -n 20 --no-pager"
echo "  systemctl enable agh-report.timer agh-report-web.service"
echo "  systemctl restart agh-report.timer agh-report-web.service"
