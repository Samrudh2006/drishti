#!/usr/bin/env bash
# The device proof, in one shell.
#
# This is a script file rather than a list of lines under the workflow's `script:`
# because reactivecircus/android-emulator-runner runs each line of that input in its own
# shell: a `cd`, a `set -e` or a variable set on one line is gone by the time the next
# line starts. The first run of the job proved it - `cd voiceagent` ran on its own, and
# the line after it could not find the file the cd was written for, so the job failed
# before it installed anything.
#
# Everything below is unchanged from the workflow it came out of: the same install, the
# same minute of running, the same empty crash buffer, the same accessibility service and
# the same connectedDebugAndroidTest.
set -euo pipefail

cd "$(dirname "$0")/.."

bash voice-module/tools/fetch_jni.sh app/src/main/jniLibs
./gradlew --no-daemon assembleDebug assembleDebugAndroidTest
adb install -r app/build/outputs/apk/debug/app-debug.apk

# The first item on the page and the one that makes the rest matter: it opens and stays
# open, with nothing in the crash buffer for a minute.
# The launcher activity is .ui.MainActivity under the app.voiceagent namespace, so the
# component is app.drishti/app.voiceagent.ui.MainActivity. The first version of this
# check named app.voiceagent.MainActivity, which does not exist: am start answered
# "Error type 3 ... does not exist" and the job failed having installed a perfectly good
# APK and never opened it.
adb shell am start -n app.drishti/app.voiceagent.ui.MainActivity
sleep 60
if adb shell dumpsys activity processes | grep -q 'app.drishti'; then
  echo "OPEN: the app is still running after a minute"
else
  echo "OPEN: the app is NOT running after a minute" >&2
  # A red that says only "not running" costs the next person the same hour this cost.
  echo "OPEN: crash buffer, last 40 lines:" >&2
  adb logcat -d -b crash | tail -40 >&2 || true
  echo "OPEN: main buffer, last 40 lines:" >&2
  adb logcat -d | tail -40 >&2 || true
  exit 1
fi
crashes=$(adb logcat -d -b crash | grep -c 'app.drishti' || true)
echo "OPEN: $crashes crash-buffer lines for app.drishti"
test "$crashes" -eq 0

# The accessibility service, enabled the way the page says, then the tests that ask it
# for nodes from a real screen.
adb shell settings put secure accessibility_enabled 1
adb shell settings put secure enabled_accessibility_services app.drishti/app.voiceagent.service.AgentAccessibilityService

# What the system thinks it has bound, said out loud before the test asks. The test waits
# ten seconds for the service to connect and then fails; without this line the next run
# only repeats that sentence. `connectedDebugAndroidTest` installs the APKs again, so the
# question this answers is whether the service was bound before that reinstall happened.
echo "ACCESSIBILITY: the service as the system sees it, before the instrumented tests:"
adb shell dumpsys accessibility | grep -iE "Service\[|bound|enabled services|installed" | head -20 || true

./gradlew --no-daemon connectedDebugAndroidTest

echo 'NOT COVERED: Voice ID (no audio injection over adb) and vision (an emulator network is not a phone network)' >> "$GITHUB_STEP_SUMMARY"
