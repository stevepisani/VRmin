#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_local.py
mkdir -p build/test
javac -d build/test android/src/main/java/org/questvrbridge/client/Wire.java WireTest.java
java -cp build/test org.questvrbridge.client.WireTest
if [[ "$(uname -s)" == Darwin ]]; then python3 build.py mac; fi
