#!/usr/bin/env bash
# map-drift plugin 的 Python 啟動器。
#
# 責任：找出這台機器可用的 Python 直譯器，把所有參數原封轉交，並確保 UTF-8 輸出。
# 跨平台差異只集中在這一支：Windows（Git Bash）通常是 python，macOS / Linux 是 python3。
#
# 任何情況都以 exit 0 收場——本 plugin 是軟提醒，找不到 Python 就靜默略過，
# 絕不能讓使用者的每一次 Read 因為環境缺件而噴錯。

set -u

export PYTHONIOENCODING=utf-8

find_python() {
    for candidate in python3 python py; do
        if command -v "$candidate" >/dev/null 2>&1; then
            # py 啟動器需帶 -3 才會選到 Python 3
            if [ "$candidate" = "py" ]; then
                echo "py -3"
            else
                echo "$candidate"
            fi
            return 0
        fi
    done
    return 1
}

PY="$(find_python)" || exit 0

# shellcheck disable=SC2086
exec $PY "$@"
