#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_local.py
python3 -B test_windows.py
python3 -B test_mixed.py
mkdir -p build/test
src=android/src/main/java/org/questvrbridge/client
javac -d build/test "$src/Config.java" ConfigTest.java "$src/Wire.java" "$src/Session.java" WireTest.java SessionTest.java
java -cp build/test org.questvrbridge.client.WireTest
java -cp build/test org.questvrbridge.client.ConfigTest
python3 -B test_sessions.py
python3 -B test_interop.py
if [[ "$(uname -s)" == Darwin ]]; then
  python3 build.py mac
  build/capture --self-test
fi
python3 -B test_capture.py
