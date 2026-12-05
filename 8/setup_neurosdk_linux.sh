#!/usr/bin/env bash
# Ставит BrainBit NeuroSDK2 для headband_linux.py в 8/neurosdk_linux/ (без установки в систему).
#   libneurosdk2.so        — github.com/BrainbitLLC/linux_neurosdk2, сборка ubuntu24_04 v1.0.6.39
#                            (только в ней есть HeadBand; сборка astra 1.0.6.33 — без него)
#   neurosdk/              — Python-обёртка pyneurosdk2 1.0.15 (PyPI, MIT), загрузчик правится на локальную .so
#   libneurosdk_compat.so  — прокладка из neurosdk_compat.c: функции glibc 2.38 / GLib 2.80 / libc++abi 18,
#                            которых нет в Ubuntu 22.04; patch_neurosdk.py снимает с .so требования GLIBC_2.36/2.38
# Системные зависимости (один раз): sudo apt install libc++1 libc++abi1 libglib2.0-dev
set -euo pipefail
cd "$(dirname "$0")"
DEST=neurosdk_linux
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$DEST"

curl -fsSL -o "$TMP/sdk.deb" https://raw.githubusercontent.com/BrainbitLLC/linux_neurosdk2/main/package/ubuntu24_04/libneurosdk2.deb
dpkg-deb -x "$TMP/sdk.deb" "$TMP/deb"
cp "$TMP/deb/usr/lib/libneurosdk2.so" "$DEST/"
python3 patch_neurosdk.py "$DEST/libneurosdk2.so"

URL=$(curl -fsSL https://pypi.org/pypi/pyneurosdk2/1.0.15/json | python3 -c "import json,sys;print(json.load(sys.stdin)['urls'][0]['url'])")
curl -fsSL -o "$TMP/py.tar.gz" "$URL"
tar xzf "$TMP/py.tar.gz" -C "$TMP"
rm -rf "$DEST/neurosdk"
cp -r "$TMP"/pyneurosdk2-*/neurosdk "$DEST/"
cp "$TMP"/pyneurosdk2-*/LICENSE "$DEST/LICENSE.pyneurosdk2"
rm -rf "$DEST/neurosdk/libs"
python3 - "$DEST/neurosdk/neuro_lib_load.py" <<'EOF'
import sys
p = sys.argv[1]; s = open(p).read()
old = '''elif sys.platform.startswith("linux"):
    _libname = "libneurosdk2.so"'''
new = '''elif sys.platform.startswith("linux"):
    # T2S: .so лежит рядом с пакетом (8/neurosdk_linux/), без установки в систему
    _local = pathlib.Path(__file__).parent.parent.resolve() / "libneurosdk2.so"
    _libname = _local if _local.exists() else "libneurosdk2.so"'''
assert old in s, "neuro_lib_load.py изменился — поправьте вручную"
open(p, "w").write(s.replace(old, new))
EOF

[ -e /lib/x86_64-linux-gnu/libc++abi.so.1 ] || { echo "Нет libc++abi: sudo apt install libc++1 libc++abi1 — и запустите ещё раз"; exit 1; }
gcc -shared -fPIC -O2 -o "$DEST/libneurosdk_compat.so" neurosdk_compat.c $(pkg-config --cflags --libs glib-2.0) -l:libc++abi.so.1
python3 -c "
import ctypes, os
ctypes.CDLL('$DEST/libneurosdk_compat.so', mode=ctypes.RTLD_GLOBAL)
ctypes.CDLL('$DEST/libneurosdk2.so', mode=os.RTLD_NOW)" && echo "Готово: $DEST (libneurosdk2.so загружается)"
