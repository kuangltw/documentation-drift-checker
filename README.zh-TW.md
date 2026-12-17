# Documentation Drift Checker

[English](README.md) | [繁體中文](README.zh-TW.md)

[產品定位](docs/PRODUCT.zh-TW.md)

> 舊版外掛使用者請先停用舊外掛，再安裝新版，避免重複 Hook。舊指令 `/map-drift` 已更名為 `/docs-drift`，重複的 `commands/map-drift.md` 已移除。

Claude Code plugin：讀取架構 map 文件時，自動檢查它引用的程式碼路徑是否已經失效。

## 解決什麼問題

map（架構地圖、模組導覽、檔案索引，隨你怎麼叫）是人工寫的快照。
程式碼會變，map 不會自己變。

麻煩的是**過期的 map 不會報錯**——它會很有自信地給出一條已經不存在的路徑，
照著走才撞牆。程式碼寫錯路徑會編譯失敗、設定檔指錯會啟動失敗，
唯獨文件寫錯路徑，什麼事都不會發生。

而且撞牆的往往是「乖乖先查了文件」的那次。

這支 plugin 把這種無聲失效，變成 Read 當下就看得到的警告。

## 安裝

```
/plugin marketplace add https://github.com/kuangltw/documentation-drift-checker
/plugin install documentation-drift-checker@documentation-drift-checker
```

需要 `python3`（或 Windows 上的 `python`）與 `bash`。
Windows 用 Git Bash 即可，不需要額外安裝任何東西。

## 快速開始

這套工具只負責檢查 map，不會幫你產生 map。專案裡沒有檔名以 `-map.md` 結尾的檔案時，什麼都不會被檢查，`/docs-drift` 也只會顯示 0 支 map。這是正常現象，不是故障。

1. 在你的 repo 裡新增一份 map，例如 `orders-map.md`。用反引號或表格儲存格寫出程式碼路徑；路徑要有副檔名，第一段必須是 repo 實際存在的頂層目錄（`.claude/` 這類點開頭的目錄也算）：

   ```markdown
   # 訂單模組 map

   - 入口：`src/orders/create.py`
   - 金額計算：`src/orders/pricing.py:120`
   - 設定：`config/orders.yaml`
   ```

   也可以請 Claude 代寫：「幫 `src/orders/` 寫一份 `orders-map.md`，列出主要檔案和各自的用途。」

2. 讓 Claude 讀取這份檔案。如果 `src/orders/pricing.py` 不存在，就會跳出提醒並列出找不到的路徑；全部存在時完全靜默。

3. 想一次盤點整個 repo，執行 `/docs-drift`。

## 兩種用法

**自動（不用做任何事）**

每次 Read 到檔名結尾為 `-map.md` 的檔案時自動檢查一次。
**有失效路徑才會出聲，乾淨時完全靜默。**

**手動全庫盤點**

```
/docs-drift
```

列出目前 repo 內所有 map 的漂移狀況。也可以直接跑：

```bash
bash hooks/run-python.sh hooks/check_map_drift.py --full
```

## 漂移分級與涵蓋範圍

| 級別 | 定義 | 本 plugin |
|---|---|---|
| **L1 路徑不符** | map 引用的檔案在當前分支找不到 | ✅ 自動提醒（唯一會主動出聲的） |
| **L2 內容漂移** | 檔案還在，但 commit 比 map 新 | 只在 `--full` 列出，不主動提醒 |
| **L3 錨點漂移** | map 提到的方法名已不存在 | ❌ 不做，見下方說明 |
| **L4 語意漂移** | 程式碼沒變、但現實變了 | ❌ 機器測不到 |

### L1 說的是「找不到」，不是「map 錯了」

這兩件事必須分開，因為**處理方式相反**：

| 情況 | 該做的事 |
|---|---|
| 該功能在其他分支、尚未合併到目前這支 | **不要動 map**。切到對的分支，或知道它還沒合併 |
| map 真的過期（檔案改名／移除） | 查證新路徑後更新 map |

實際遇過的一組案例，同一支 map 裡兩條「找不到」，原因完全不同：

- 一條在**尚未合併的功能分支**上確實存在 → **map 沒錯，是檢查的分支還沒合併**
- 另一條查遍所有分支都沒有 → 那是 map 當初寫下的**規劃內容，從未實作**

**同樣的症狀、相反的處置。** 這就是為什麼工具不替你下結論。

所以提醒文字一律會標出當前分支名，並把兩種可能都列出來。
**看到提醒的第一件事是確認自己在哪個分支，不是去改 map。**

查證方式：

```bash
git log --all --oneline -- <路徑>     # 這個檔在任何分支出現過嗎
git rev-parse <分支名>                # 非 ASCII 分支名建議先轉成 commit hash 再用
```

> ⚠️ 含中文等非 ASCII 字元的分支名，透過 shell argv 傳給 git 在部分環境
> （Windows Git Bash）會失敗。先用 `rev-parse` 取得 hash、改用 hash 操作比較穩。

### 為什麼不做 L3

實測過：方法可能定義在 map 未引用的檔案、或路徑前綴不同的目錄下，
在「map 引用的檔案」範圍內搜尋會大量誤報（實測 25 條裡幾乎全錯）。

**會亂叫的警告等於沒有警告**，所以拿掉。

### L4 是這套的天花板

像「本機 checkout 接的是 mock 資料、正式環境已接真資料」
「新舊架構並存、以新為主」這類知識，程式碼一個字都沒變也可能過期，
git 上沒有任何訊號。這一層只能靠人在收尾時複查，工具幫不上。

**所以跑過乾淨不等於 map 可信，只等於「路徑還在」。**

## 誤報防制

map 裡除了 repo 根的完整路徑，也常寫「同目錄下的相對路徑」
（例如 `views/js/foo/bar.js`）。那種路徑無法從 repo 根解析，
若一併驗證會產生必然失敗的假警報。

本 plugin 會**動態讀取 repo 實際的頂層目錄名**，只驗證第一段命中的路徑。
在一個實際專案上實測，這條規則把 24 條 L1 濾到 2 條，剩下 2 條均經人工確認為真。

### 以點開頭的目錄也會被檢查

map 引用的路徑，若第一段是程式碼基準目錄下實際存在、以點開頭的頂層目錄（例如 `.claude/hooks/x.js`、`.github/workflows/ci.yml`），會和其他路徑一樣被檢查，只排除 `.git` 本身。`./src/x.js` 這類相對寫法仍會被忽略。

## 設定

兩個都是選用的，多數情況不必動。

### 要檢查哪些副檔名

預設涵蓋常見語言（php、js、ts、py、rb、go、java、rs、sql、vue、yaml…）。
要縮小或擴充，設 `MAP_DRIFT_EXTS`（逗號或空白分隔，開頭的點可加可不加）：

```json
"env": { "MAP_DRIFT_EXTS": "py,pyi,toml" }
```

刻意**不放寬成「任何副檔名」**：那會把 map 裡的 `.md`、`.png`、版本號一起抓進來，
而抓錯的代價是報出一條根本不該檢查的路徑。誤報比漏報更傷——
它會讓人很快學會忽略這個提醒，那等於整支工具失效。

### 程式碼基準目錄怎麼決定

依序：

1. 命令列 `--code-root`
2. **map 所在 repo 的 git root**（預設，零設定即可用）
3. 環境變數 `MAP_DRIFT_CODE_ROOT`（僅在第 2 項對不到任何路徑時才啟用）

第 2 項讓「map 與程式碼同 repo」的情況自動命中，也自動適應 git worktree
與巢狀子模組——各自往上找到自己的 git root，比對的永遠是當下那份程式碼。

**為什麼環境變數排在 git root 後面？** 直覺會把「使用者明講的設定」排最前面，
但那會壞掉一個更常見的情境：在 git worktree 裡工作時，worktree 內的 map
會被拿去比對環境變數指的主 checkout，報出一串與當下分支無關的路徑。
**修好獨立知識庫的代價變成弄壞 worktree，不划算。**

所以改成後備：只有當一支 map「用自己 repo 的 git root 一條引用都抽不到」時才啟用。
那正是獨立知識庫的特徵——知識庫 repo 的頂層目錄名對不上 map 裡寫的路徑前綴，
引用會被誤報防制規則全數濾掉而靜默通過（**這種靜默比誤報更危險，因為看起來像「乾淨」**）。

設法（放在 Claude Code 的 `settings.json`，只影響本工具、不污染整台機器）：

```json
"env": { "MAP_DRIFT_CODE_ROOT": "<你的程式碼 repo 絕對路徑>" }
```

只有把 map 放在獨立知識庫的人才需要設；map 與程式碼同 repo 的話不必動它。

## 不會做的事

- **不會自動修改任何 map。** 它只告訴你哪支該複查，實際更新由人判斷——
  因為判斷新路徑需要理解業務語意，那正是機器測不到的那層。
- **不建索引、不留快取。** 每次都直接問檔案系統，所以它自己不會過期。
- **永遠不阻擋流程。** 任何錯誤都靜默略過，exit 0。

## 疑難排解與已知限制

- **完全沒有警告，不確定是乾淨還是壞了？** 設定環境變數 `MAP_DRIFT_DEBUG=1`
  （同樣放在 `settings.json` 的 `env`），被吞掉的例外會寫到 stderr；預設維持靜默。
- **啟動器會自動挑選可用的 Python 3。** 它依序試跑 `python3`、`python`、`py -3`，
  會略過 Windows 的 Microsoft Store 假捷徑；全都不能用時才靜默略過。
- **大小寫：** Windows 與 macOS 的檔案系統不分大小寫，map 把 `src/A.py` 寫成 `src/a.py`
  在這兩個平台不會被發現，在 Linux 才會報找不到。
- **含 `..` 的路徑（如 `src/../x.py`）一律忽略**，不會去檢查 repo 以外的位置。

## 開發與測試

測試只用標準函式庫，不必安裝任何套件：

```bash
python -m unittest discover -s tests -v
```

## 授權

MIT
