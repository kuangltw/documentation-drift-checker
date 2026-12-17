#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""map 漂移偵測：檢查架構 map 文件引用的程式碼路徑是否仍與現況相符。

問題
----
map 是人工寫的快照，程式碼會變、map 不會自己變。過期的 map 不會報錯，
它會很有自信地給出一條已失效的路徑，照著走就撞牆。本工具把這種「無聲失效」
變成可見的警告。

漂移分級
--------
L1 硬漂移：map 引用的檔案已不存在 → 照著走必定撞牆。**本工具只處理這一級。**
L2 內容漂移：檔案還在但 commit 比 map 新 → 只能標記待複查（--full 模式才算）
L3 錨點漂移：map 提到的方法名已不存在 → 已驗證誤判率過高，本版不做
L4 語意漂移：程式碼沒變但現實變了（正式站設定、新舊主從關係）→ 機器測不到

為什麼不做 L3：方法可能定義在 map 未引用的檔案、或路徑前綴不同的目錄下，
在「map 引用的檔案」範圍內搜尋會大量誤報。會亂叫的警告等於沒有警告。

用法
----
--hook                 由 PostToolUse hook 呼叫：從 stdin 讀 Claude Code 傳入的 JSON，
                       只做 L1、不呼叫 git（毫秒級），有問題才輸出 additionalContext
--full [--root <路徑>] 全掃該 repo 內所有 map，做 L1+L2（呼叫 git，較慢，供人工盤點）

永遠 exit 0，不阻擋任何流程。
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import traceback

# 副檔名清單決定「什麼算程式碼引用」。預設涵蓋常見語言，可用環境變數覆寫：
#     MAP_DRIFT_EXTS="php,js,vue"
# 刻意不放寬成「任何副檔名」：那會把 map 裡的 .md、.png、版本號一起抓進來，
# 而抓錯的代價是報出一條根本不該檢查的路徑——誤報比漏報更傷，
# 會讓人很快學會忽略這個提醒，那等於整支工具失效。
DEFAULT_EXTS = ('php js jsx mjs cjs ts tsx py rb go rs java kt swift c h cc cpp hpp '
                'cs scala sh bash sql vue svelte css scss less html twig erb '
                'json yml yaml toml')


def debug(msg=None):
    """除錯輸出：只有設定環境變數 MAP_DRIFT_DEBUG=1 時才寫到 stderr。

    本工具設計上「永遠靜默、永遠 exit 0」，代價是壞掉時與「乾淨」看起來一模一樣。
    這個開關讓使用者能在不改變預設行為的前提下查出被吞掉的例外。
    未帶 msg 時輸出目前例外的完整 traceback。
    """
    if os.environ.get('MAP_DRIFT_DEBUG') in (None, '', '0'):
        return
    try:
        sys.stderr.write((msg + '\n') if msg else traceback.format_exc())
    except Exception:
        pass


def ext_pattern():
    """組出副檔名的比對片段；環境變數 MAP_DRIFT_EXTS 可整組覆寫。

    接受逗號或空白分隔，容忍使用者多打了開頭的點（".php" 與 "php" 等價）。
    """
    raw = os.environ.get('MAP_DRIFT_EXTS') or DEFAULT_EXTS
    exts = [re.escape(e.strip().lstrip('.')) for e in re.split(r'[,\s]+', raw) if e.strip()]
    return '(?:%s)' % '|'.join(exts or ['php'])


_EXT = ext_pattern()

# map 中引用程式碼路徑的兩種寫法：反引號包住的、以及表格儲存格內的裸路徑。
# 反引號內允許路徑後帶行號註記——實際 map 的寫法很多樣（`x.py:890`、`x.py:444-447`、
# `x.py:47-63,229-244`、`x.py:42 / :70`、`x.py:404（附註文字）`），因此只要求
# 「: 後以數字開頭」，其餘到閉反引號前一律放行；捕捉組只取路徑本身，
# 行號不參與存在性檢查。
BACKTICK_RE = re.compile(r'`(\.?[\w][\w/.\-]*/[\w/.\-]+\.%s)(?::\d[^`]*)?`' % _EXT)
# 裸路徑刻意不寫死開頭目錄名（apps/、src/ 之類只在單一專案成立）：
# 實際的頂層目錄由 repo_top_dirs() 動態取得後在 extract_refs 過濾，
# 那道過濾同時也是散文誤抓的主要防線。
BARE_RE = re.compile(r'(?<![`\w/.])(\.?[\w][\w/.\-]*/[\w/.\-]+\.%s)(?![`\w])' % _EXT)

# 明顯不是「repo 內程式碼」的引用，排除以免誤報
SKIP_RE = re.compile(r'^(https?:|//|node_modules/|vendor/)', re.I)


def find_git_root(start_path):
    """由給定檔案往上找最近的 .git 目錄，作為程式碼基準目錄。

    團隊 repo 的 map 與程式碼同在一個 repo，往上找即可零設定命中；
    找不到時回傳 None，由呼叫端決定是否退回環境變數指定的路徑。
    """
    p = os.path.abspath(start_path)
    if os.path.isfile(p):
        p = os.path.dirname(p)
    while True:
        if os.path.exists(os.path.join(p, '.git')):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def env_code_root():
    """取得環境變數 MAP_DRIFT_CODE_ROOT 指定的目錄；未設或不存在時回 None。"""
    env = os.environ.get('MAP_DRIFT_CODE_ROOT')
    return env if (env and os.path.isdir(env)) else None


def resolve_code_root(map_path, explicit=None, text=None):
    """決定要用哪個目錄當程式碼基準。

    優先序：命令列指定 > map 所在 repo 的 git root > 環境變數 MAP_DRIFT_CODE_ROOT。

    環境變數刻意排在 git root **之後**而非之前。map 與程式碼同 repo 是常態，
    往上找 git root 本來就正確，而且在 git worktree 下會自動跟著當前工作目錄走；
    若讓環境變數優先，worktree 內的 map 會被拿去比對主 checkout，報出一堆與
    當下分支無關的路徑——修好獨立知識庫的代價變成弄壞 worktree，不划算。

    因此只在「這份 map 用自己 repo 的 git root 一條引用都抽不到」時才退回環境變數。
    那正是「map 放在獨立知識庫、程式碼在另一個 repo」的特徵：知識庫 repo 的頂層
    目錄名對不上 map 裡寫的 `apps/...`，路徑會被 extract_refs 全數濾掉而靜默通過。
    需要傳入 map 內容才判斷得出來；未傳 text 時維持原本的 git root 行為。
    """
    if explicit:
        return explicit
    git_root = find_git_root(map_path)
    if not git_root:
        return env_code_root()
    if text is None or extract_refs(text, git_root):
        return git_root
    return env_code_root() or git_root


def repo_top_dirs(code_root):
    """列出 repo 根目錄下實際存在的頂層目錄名，供路徑過濾使用。

    動態取得而非寫死目錄名，這樣同一支 plugin 換到別的 repo 也能用。
    以點開頭的目錄（.claude、.github 等）也納入，只排除 .git 本身。
    """
    try:
        return {d for d in os.listdir(code_root)
                if os.path.isdir(os.path.join(code_root, d)) and d != '.git'}
    except Exception:
        debug()
        return set()


def extract_refs(text, code_root=None):
    """從 map 內容抽出被引用的程式碼相對路徑（去重後排序）。

    map 裡除了 repo 根的完整路徑，也常出現「同目錄下的相對路徑」寫法
    （例如 `views/js/xxx/yyy.js`）。那種路徑無法從 repo 根解析，若一併驗證
    會產生必然失敗的假警報，因此只保留第一段確實是 repo 頂層目錄的路徑。
    """
    refs = set(BACKTICK_RE.findall(text))
    refs |= set(BARE_RE.findall(text))
    refs = {r for r in refs if not SKIP_RE.match(r)}
    # 含 .. 的路徑可以跳出 repo（src/../../x.py 通過頂層目錄過濾後會去檢查 repo 外的位置），
    # 而且「map 該引用 repo 內的檔案」本來就不會寫 ..，直接排除。
    refs = {r for r in refs if '..' not in r.split('/')}
    if code_root:
        tops = repo_top_dirs(code_root)
        if tops:
            refs = {r for r in refs if r.split('/', 1)[0] in tops}
    return sorted(refs)


def read_text(path):
    """讀檔並容錯：任何讀取失敗都回空字串，不讓 hook 因為單一檔案出錯而中斷。"""
    try:
        with io.open(path, encoding='utf-8', errors='ignore') as f:
            return f.read()
    except Exception:
        debug()
        return ''


def check_l1(text, code_root):
    """L1 檢查：回傳 (引用總數, 已不存在的路徑清單)。純檔案系統操作，不呼叫 git。

    接收已讀出的內容而非路徑，因為呼叫端得先讀檔才推斷得出 code_root，
    再讀一次只是白費 IO。
    """
    if not text or not code_root:
        return 0, []
    refs = extract_refs(text, code_root)
    missing = [r for r in refs
               if not os.path.exists(os.path.join(code_root, r.replace('/', os.sep)))]
    return len(refs), missing


def git_output(args, timeout):
    """執行 git 並取回 stdout，一律以 UTF-8 解碼；失敗回空字串。

    這裡刻意不用 subprocess 的 text=True。text=True 會改用系統預設編碼解碼，
    在中文 Windows 上是 CP950，而 git 對外吐的是 UTF-8 位元組——分支名一旦含
    非 ASCII 字元（用母語命名分支很常見），兩者一碰就拋 UnicodeDecodeError，
    讓呼叫端誤判成「查不到」，分支名整個消失。errors='replace' 是最後一道兜底：
    寧可顯示成問號，也不讓解碼例外影響流程。
    """
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout,
                           encoding='utf-8', errors='replace')
        return r.stdout.strip()
    except Exception:
        debug()
        return ''


def git_timestamp(repo, rel_path):
    """取得檔案在 repo 中最後一次 commit 的 unix timestamp；查不到回 None。"""
    s = git_output(['git', '-C', repo, 'log', '-1', '--format=%ct', '--', rel_path], 20)
    try:
        return int(s) if s else None
    except ValueError:
        return None


def current_branch(code_root):
    """取得目前簽出的分支名；取不到回 None。

    只在確定要發警告時才呼叫，平常的乾淨路徑不會付這個 git 成本。
    分支名常含中文，解碼一律走 git_output 統一處理。
    """
    b = git_output(['git', '-C', code_root, 'rev-parse', '--abbrev-ref', 'HEAD'], 5)
    return b or None


def build_warning(map_path, code_root, total, missing):
    """組出要餵給 Claude 的提醒文字。抽成函式以便單獨調整措辭。

    措辭刻意保持中性：「當前分支找不到」不等於「map 過期」。
    實測過一個真實案例——map 描述的新架構頁確實存在，只是在尚未合併的功能分支上，
    而檢查是在主線跑的。若這裡武斷斷言 map 失效，反而會誤導讀者
    去「修正」一份其實正確的文件。因此一律列出分支名並把兩種可能都講明。
    """
    branch = current_branch(code_root)
    where = '當前分支（%s）' % branch if branch else '目前的工作目錄'
    lines = ['[map 路徑提醒] %s' % os.path.basename(map_path),
             '此 map 引用的 %d 條程式碼路徑中，下列檔案在%s找不到：' % (total, where)]
    for m in missing[:6]:
        lines.append('  - %s' % m)
    if len(missing) > 6:
        lines.append('  ...另有 %d 條' % (len(missing) - 6))
    lines.append('可能原因：(1) 該功能在其他分支、尚未合併到目前這支；'
                 '(2) map 已過期，檔案改名或移除。')
    lines.append('這兩種的處理方式相反——先確認是哪一種再動手，'
                 '不要直接把 map 當成錯的去改。')
    return '\n'.join(lines)


def run_hook(explicit_root):
    """PostToolUse hook 模式：從 stdin 讀 Claude Code 傳入的 JSON 並視情況發出警告。

    每一次 Read 都會叫起本函式，因此「不是 map 就立刻返回」必須是最前面的判斷，
    整體成本才壓得住。只有偵測到 L1 硬漂移時才輸出；乾淨時完全靜默，不佔 context。
    """
    try:
        raw = sys.stdin.read()
    except Exception:
        debug()
        return
    if not raw or not raw.strip():
        return
    try:
        data = json.loads(raw)
    except Exception:
        debug()
        return

    map_path = ((data.get('tool_input') or {}).get('file_path') or '')
    if not re.search(r'-map\.md$', map_path, re.I):
        return

    text = read_text(map_path)
    code_root = resolve_code_root(map_path, explicit_root, text)
    if not code_root:
        return
    total, missing = check_l1(text, code_root)
    if not missing:
        return

    payload = {
        'hookSpecificOutput': {
            'hookEventName': 'PostToolUse',
            'additionalContext': build_warning(map_path, code_root, total, missing),
        }
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


def iter_maps(root):
    """走訪 repo 內所有 *-map.md，略過 .git 與相依套件目錄。"""
    skip_dirs = {'.git', 'node_modules', 'vendor', '__pycache__'}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fn in filenames:
            if fn.lower().endswith('-map.md'):
                yield os.path.join(dirpath, fn)


def count_shared_refs(entries):
    """統計每條路徑被幾支 map 引用，用來辨識「共用檔」。

    像路由表、共用設定這種被所有人改的檔案，會同時出現在多支 map 裡。
    它的異動幾乎都與個別 map 的主題無關，若一併算進 L2 會製造大量雜訊，
    因此改為標註而非隱藏——讓讀者自己判斷，但不必逐條追。

    接收已解析好的 entries（每筆含各自的 code_root 與 refs），而非自行重讀所有 map，
    這樣每支 map 的引用都是用它自己那份 code_root 抽出來的，不會因為統一套用
    掃描目錄的 git root 而在獨立知識庫情境下整批抽空。
    """
    counter = {}
    for e in entries:
        for r in set(e['refs']):
            counter[r] = counter.get(r, 0) + 1
    return {r for r, n in counter.items() if n >= 2}


def run_full(root, explicit_root):
    """全掃模式：盤點 repo 內所有 map 的 L1／L2 狀況並列表輸出。"""
    root = os.path.abspath(root or os.getcwd())
    git_root = find_git_root(root) or root
    entries = []
    for mp in sorted(iter_maps(root)):
        text = read_text(mp)
        code_root = resolve_code_root(mp, explicit_root, text) or git_root
        refs = extract_refs(text, code_root)
        if refs:
            entries.append({'path': mp, 'code_root': code_root, 'refs': refs})
    shared = count_shared_refs(entries)

    rows = []
    for e in entries:
        mp, code_root, refs = e['path'], e['code_root'], e['refs']
        rel_map = os.path.relpath(mp, git_root).replace(os.sep, '/')
        map_ts = git_timestamp(git_root, rel_map)

        missing, newer_own, newer_shared = [], [], []
        for r in refs:
            if not os.path.exists(os.path.join(code_root, r.replace('/', os.sep))):
                missing.append(r)
            elif map_ts:
                c_ts = git_timestamp(code_root, r)
                if c_ts and c_ts > map_ts:
                    (newer_shared if r in shared else newer_own).append(r)
        rows.append({'path': mp, 'name': os.path.basename(mp), 'refs': len(refs),
                     'code_root': code_root, 'missing': missing,
                     'newer_own': newer_own, 'newer_shared': newer_shared})

    rows.sort(key=lambda x: -(len(x['missing']) * 100 + len(x['newer_own']) * 10
                              + len(x['newer_shared'])))

    print('map 漂移盤點（掃描根目錄：%s）' % root)
    print('%-2s %-46s %6s %6s %7s %7s' % ('', 'map', '引用', 'L1缺', 'L2自有', 'L2共用'))
    print('-' * 80)
    t1 = t2 = t2s = tr = 0
    for r in rows:
        flag = 'X' if r['missing'] else ('?' if r['newer_own'] else
                                         ('-' if r['newer_shared'] else 'v'))
        print('%-2s %-46s %6d %6d %7d %7d'
              % (flag, r['name'][:46], r['refs'], len(r['missing']),
                 len(r['newer_own']), len(r['newer_shared'])))
        t1 += len(r['missing']); t2 += len(r['newer_own'])
        t2s += len(r['newer_shared']); tr += r['refs']
    print('-' * 80)
    print('%d 支 map / %d 條引用：L1 找不到 %d、L2 自有檔較新 %d、L2 共用檔較新 %d'
          % (len(rows), tr, t1, t2, t2s))

    if not rows:
        # 0 支 map 時不能說「路徑都存在」：根本沒有東西被檢查，那句話會被誤讀成驗證通過。
        print()
        print('=== 沒有檢查任何項目：找不到含程式碼路徑引用的 *-map.md ===')
        print('本工具只檢查、不產生 map。請先建立檔名以 -map.md 結尾的文件，')
        print('並用反引號寫出程式碼路徑（例如 `src/foo/bar.py`），詳見 README 的「快速開始」。')
        return

    detail = [r for r in rows if r['missing']]
    print()
    if detail:
        # 逐支標出實際比對的目錄：map 可能在獨立知識庫、子模組或 worktree，
        # 各自的程式碼基準不同，只印掃描目錄的分支會把路徑歸錯地方。
        print('=== L1 明細：下列路徑在對應的程式碼目錄中找不到 ===')
        for r in detail:
            branch = current_branch(r['code_root'])
            loc = r['code_root'] + ('（分支 %s）' % branch if branch else '')
            print('[%s]  比對目錄：%s' % (r['name'], loc))
            for x in r['missing']:
                print('   找不到 : %s' % x)
        print()
        print('注意：找不到不等於 map 過期。可能是該功能在其他分支尚未合併，')
        print('也可能是 map 真的過期。兩者處理方式相反，先確認是哪一種再動手。')
        print('確認方式：git log --all --oneline -- <路徑>，或查該檔存在於哪些分支。')
    else:
        print('=== 所有 map 引用的路徑都存在 ===')
    own = [r for r in rows if r['newer_own']]
    if own:
        print()
        print('=== L2 自有檔較新：這些才值得複查 ===')
        for r in own:
            print('[%s]' % r['name'])
            for x in r['newer_own']:
                print('   %s' % x)
        print()
        print('「較新」只代表該檔在 map 寫成之後有異動，不等於 map 已錯。')
        print('建議下次要用到該 map 時順手複查，不必現在全部處理。')
    if t2s:
        print()
        print('另有 %d 條屬「共用檔」（被 2 支以上 map 引用，例如路由表或共用設定）。' % t2s)
        print('這類檔案人人都會改，異動幾乎與個別 map 的主題無關，已與自有檔分開計算。')


def main():
    ap = argparse.ArgumentParser(description='偵測架構 map 文件與程式碼現況的漂移')
    ap.add_argument('--hook', action='store_true',
                    help='hook 模式：從 stdin 讀 PostToolUse JSON，有漂移才輸出')
    ap.add_argument('--full', action='store_true', help='全掃模式：盤點所有 map')
    ap.add_argument('--root', help='全掃的起始目錄，預設為目前工作目錄')
    ap.add_argument('--code-root', help='程式碼基準目錄，預設由 map 所在 repo 自動推斷')
    args = ap.parse_args()

    if args.hook:
        run_hook(args.code_root)
        return
    run_full(args.root, args.code_root)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        debug()       # 預設靜默，永不影響呼叫端；MAP_DRIFT_DEBUG=1 時才看得到原因
    sys.exit(0)
