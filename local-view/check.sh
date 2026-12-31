#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_local.py
mkdir -p build/test
src=android/src/main/java/org/questvrbridge/client
javac -d build/test "$src/Wire.java" "$src/Session.java" WireTest.java SessionTest.java
java -cp build/test org.questvrbridge.client.WireTest
python3 -B test_sessions.py
if [[ "$(uname -s)" == Darwin ]]; then python3 build.py mac; fi
