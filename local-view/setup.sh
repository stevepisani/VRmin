#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  single|mixed|1)
    if [[ -f ../TwoDesks-debug.apk && -f ../APK.sha256 ]]; then
      echo "Checking the build artifact, then installing the isolated viewer."
      ( cd .. && shasum -a 256 -c APK.sha256 )
      python3 -B test_local.py
      python3 build.py mac
      build/capture --self-test
      python3 -B -c "from build import verify_quest; verify_quest()"
      adb -d install -r ../TwoDesks-debug.apk
    else
      echo "Checking the code and building the Mac and Quest apps."
      bash check.sh
      python3 build.py install
    fi
    ;;
  2)
    echo "Checking the code and building only the second Mac host."
    python3 -B test_local.py
    python3 build.py mac
    ;;
  *) echo "Usage: bash setup.sh mixed [--fps 30|60] [--ip 192.168.x.y], bash setup.sh single or use 1 or 2 for legacy desktop mode"; exit 2 ;;
esac
if [[ "$1" == single || "$1" == mixed ]]; then
  mode="$1"
  shift
  exec python3 host.py "$mode" --pair "$@"
fi
python3 host.py pair "$@"
exec python3 host.py serve
