#!/bin/bash
# The user-journey window tests (tests/journeys/*.py), each in a fresh Blender profile with this
# checkout's add-on and the newest Decal Press release, on a virtual display. Run before every build.
#
#   tests/journeys.sh [blender] [journey ...]      (default: every journey in tests/journeys/)
#
# Screenshots and logs go to $OUT (default /tmp/bb-journeys). DP_ZIP=<zip> uses that Decal Press
# instead of downloading the newest release with gh. Window runs share the desktop lock with the
# other sessions (/tmp/bb-blender-gui.lock). REAL_DISPLAY=1 runs them on the desktop's display and GPU
# instead of a virtual one. Exit status: the number of journeys that failed.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(dirname "$HERE")
BLENDER=${1:-$(command -v blender)}
[ $# -gt 0 ] && shift
OUT=${OUT:-/tmp/bb-journeys}
mkdir -p "$OUT"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
EXT="$WORK/res/extensions/user_default"
mkdir -p "$EXT" "$WORK/cfg"
ln -s "$REPO/bucket_builder" "$EXT/bucket_builder"
ZIP=${DP_ZIP:-}
if [ -z "$ZIP" ]; then
    gh release list -R calvin-young/blender-decal-press -L 1 --json tagName -q '.[0].tagName' > "$WORK/tag" 2>/dev/null
    if gh release download "$(cat "$WORK/tag")" -R calvin-young/blender-decal-press -p '*.zip' -D "$WORK/dp" 2>/dev/null; then
        ZIP=$(ls "$WORK"/dp/*.zip | head -1)
    fi
fi
if [ -n "$ZIP" ]; then
    mkdir -p "$EXT/decal_press" && (cd "$EXT/decal_press" && unzip -q "$ZIP")
    echo "Decal Press: $(basename "$ZIP")"
else
    echo "Decal Press: not found (label journeys will fail)"
fi
# the 3MF add-on (the owner's fork), for the export journey: THREEMF_ZIP=<zip>, else the newest local build
TMF=${THREEMF_ZIP:-$(ls -t "$HOME"/data/3mf/builds/io_mesh_3mf-*.zip 2>/dev/null | head -1)}
if [ -n "$TMF" ]; then
    mkdir -p "$EXT/ThreeMF_io" && (cd "$EXT/ThreeMF_io" && unzip -q "$TMF" && if [ -d io_mesh_3mf ]; then mv io_mesh_3mf/* . && rmdir io_mesh_3mf; fi)
    echo "3MF add-on: $(basename "$TMF")"
fi
BLENDER_USER_RESOURCES="$WORK/res" BLENDER_USER_CONFIG="$WORK/cfg" "$BLENDER" -b --factory-startup --python-expr "
import bpy, addon_utils
for m in ('bl_ext.user_default.bucket_builder', 'bl_ext.user_default.decal_press', 'bl_ext.user_default.ThreeMF_io'):
    try:
        addon_utils.enable(m, default_set=True)
    except Exception as e:
        print('not enabled:', m, e)
bpy.context.preferences.view.show_splash = False
bpy.context.preferences.view.ui_scale = 1.0
bpy.ops.wm.save_userpref()" > "$OUT/profile.log" 2>&1
if [ $# -gt 0 ]; then LIST=("$@"); else LIST=($(cd "$HERE/journeys" && ls [a-z]*.py | grep -v -e '^journey.py$' -e '_part.py$')); fi
FAILED=0
for J in "${LIST[@]}"; do
    J=${J%.py}
    START=$(date +%s)
    if [ -n "${REAL_DISPLAY:-}" ]; then      # on the desktop's own display and GPU (DISPLAY, WAYLAND_DISPLAY)
        flock /tmp/bb-blender-gui.lock env BLENDER_USER_RESOURCES="$WORK/res" BLENDER_USER_CONFIG="$WORK/cfg" \
            timeout 1500 "$BLENDER" --enable-event-simulate --python "$HERE/journeys/$J.py" -- "$OUT" \
            > "$OUT/$J.log" 2>&1
    else
        flock /tmp/bb-blender-gui.lock env BLENDER_USER_RESOURCES="$WORK/res" BLENDER_USER_CONFIG="$WORK/cfg" \
            SDL_VIDEO_FORCE_EGL=1 timeout 1500 bash "$HERE/gui_on_xvfb.sh" "$BLENDER" "$OUT" "journeys/$J.py" \
            > "$OUT/$J.log" 2>&1
    fi
    STATUS=$?
    RESULT=$(grep -E "^\[.*\] ${J^^} (OK|FAILED)" "$OUT/$J.log" | tail -1)
    if [ $STATUS -ne 0 ] || [ -z "$RESULT" ] || [[ "$RESULT" == *FAILED* ]]; then
        FAILED=$((FAILED + 1))
        echo "FAIL  $J ($(( $(date +%s) - START )) s): $OUT/$J.log"
        grep -E "FAIL |Traceback|Error" "$OUT/$J.log" | head -5 | sed 's/^/      /'
    else
        echo "ok    $J ($(( $(date +%s) - START )) s)"
    fi
done
exit $FAILED
