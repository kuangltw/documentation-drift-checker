#!/usr/bin/env bash
# documentation-drift-checker 的 Python 啟動器。
#
# 責任：找出這台機器「真的能執行」的 Python 3，把所有參數與 stdin 原封轉交，並確保 UTF-8 輸出。
# 跨平台差異只集中在這一支：Windows（Git Bash）通常是 python 或 py，macOS / Linux 是 python3。
#
# 為什麼要「試跑」而不是只用 command -v 判斷：
#   Windows 10/11 在 PATH 上預設放有 Microsoft Store 的假捷徑
#   （WindowsApps\python3.exe）。command -v 找得到它，但執行時只會印出
#   "Python was not found" 並以非 0 結束，等於每次 Read 都噴錯。
#   所以每個候選都先跑一行 Python 確認它真的是 Python 3。
#
# 任何情況都以 exit 0 收場——本 plugin 是軟提醒，找不到可用的 Python 就靜默略過，
# 絕不能讓使用者的每一次 Read 因為環境缺件而噴錯。
# 因此不使用 exec：exec 會讓失敗的結束碼直接傳回給呼叫端。

set -u

export PYTHONIOENCODING=utf-8

CHECK='import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)'

# 依序試跑候選直譯器；成功時把可用的指令放進全域陣列 PY。
find_python() {
    local candidate
    for candidate in python3 python py; do
        command -v "$candidate" >/dev/null 2>&1 || continue
        if [ "$candidate" = "py" ]; then
            # py 啟動器需帶 -3 才會選到 Python 3
            if py -3 -c "$CHECK" >/dev/null 2>&1; then
                PY=(py -3)
                return 0
            fi
        elif "$candidate" -c "$CHECK" >/dev/null 2>&1; then
            PY=("$candidate")
            return 0
        fi
    done
    return 1
}

PY=()
find_python || exit 0

"${PY[@]}" "$@"
exit 0
