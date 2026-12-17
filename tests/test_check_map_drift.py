"""check_map_drift 的回歸測試。只用標準函式庫（unittest），不需安裝任何套件。

執行：python -m unittest discover -s tests -v
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'hooks', 'check_map_drift.py')
LAUNCHER = os.path.join(ROOT, 'hooks', 'run-python.sh')


def load_module():
    spec = importlib.util.spec_from_file_location('check_map_drift', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cmd = load_module()


class TempRepo(unittest.TestCase):
    """每個測試一個假 repo：有 .git 目錄、src/ 與 .claude/ 兩個頂層目錄。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        os.mkdir(os.path.join(self.dir, '.git'))
        self.touch('src/a.py')
        self.touch('.claude/hooks/x.js')

    def touch(self, rel, text='x'):
        p = os.path.join(self.dir, *rel.split('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def hook(self, map_text, env=None, map_rel='doc-map.md'):
        """以子行程跑 --hook，回傳 (stdout, 結束碼)。"""
        mp = self.touch(map_rel, map_text)
        e = dict(os.environ, **(env or {}))
        e.pop('MAP_DRIFT_CODE_ROOT', None) if not (env and 'MAP_DRIFT_CODE_ROOT' in env) else None
        r = subprocess.run([sys.executable, SCRIPT, '--hook'], capture_output=True,
                           input=json.dumps({'tool_input': {'file_path': mp}}),
                           encoding='utf-8', env=e)
        return r.stdout, r.returncode


class ExtractRefs(TempRepo):
    def refs(self, text):
        return cmd.extract_refs(text, self.dir)

    def test_backtick_and_bare_and_line_numbers(self):
        text = ('`src/a.py` `src/b.py:12` `src/c.py:4-9,20-30` `src/d.py:42 / :70`\n'
                '| 欄 | src/e.py |\n')
        self.assertEqual(self.refs(text),
                         ['src/a.py', 'src/b.py', 'src/c.py', 'src/d.py', 'src/e.py'])

    def test_dot_prefixed_top_dir_is_checked(self):
        self.assertEqual(self.refs('`.claude/hooks/x.js`'), ['.claude/hooks/x.js'])

    def test_relative_dot_slash_is_ignored(self):
        self.assertEqual(self.refs('see ./src/a.py here'), [])

    def test_unknown_top_dir_is_filtered(self):
        self.assertEqual(self.refs('`views/js/x.js` `src/a.py`'), ['src/a.py'])

    def test_urls_and_vendor_are_skipped(self):
        self.assertEqual(self.refs('https://example.com/src/a.py `vendor/x/y.php`'), [])

    def test_unlisted_extension_is_ignored(self):
        self.assertEqual(self.refs('`src/logo.png` `src/NOTES.md`'), [])

    def test_parent_dir_traversal_is_dropped(self):
        self.assertEqual(self.refs('`src/../../etc/passwd.py` `src/a.py`'), ['src/a.py'])

    def test_env_ext_override(self):
        old = os.environ.get('MAP_DRIFT_EXTS')
        os.environ['MAP_DRIFT_EXTS'] = '.md'
        try:
            m = load_module()
            self.assertEqual(m.extract_refs('`src/NOTES.md` `src/a.py`', self.dir),
                             ['src/NOTES.md'])
        finally:
            if old is None:
                os.environ.pop('MAP_DRIFT_EXTS')
            else:
                os.environ['MAP_DRIFT_EXTS'] = old


class HookMode(TempRepo):
    def test_missing_path_warns(self):
        out, code = self.hook('`src/a.py` `src/gone.py:3`')
        self.assertEqual(code, 0)
        self.assertIn('src/gone.py', json.loads(out)['hookSpecificOutput']['additionalContext'])

    def test_clean_map_is_silent(self):
        out, code = self.hook('`src/a.py`')
        self.assertEqual((out, code), ('', 0))

    def test_non_map_file_is_ignored(self):
        out, code = self.hook('`src/gone.py`', map_rel='README.md')
        self.assertEqual((out, code), ('', 0))

    def test_dot_prefixed_missing_path_warns(self):
        out, _ = self.hook('`.claude/hooks/gone.js`')
        self.assertIn('.claude/hooks/gone.js', out)

    def test_traversal_ref_is_not_reported(self):
        out, _ = self.hook('`src/../../../nope/x.py`')
        self.assertEqual(out, '')

    def test_garbage_stdin_is_silent_exit_0(self):
        r = subprocess.run([sys.executable, SCRIPT, '--hook'], input='not json',
                           capture_output=True, encoding='utf-8')
        self.assertEqual((r.stdout, r.returncode), ('', 0))

    def test_debug_env_shows_reason_on_stderr_only(self):
        r = subprocess.run([sys.executable, SCRIPT, '--hook'], input='not json',
                           capture_output=True, encoding='utf-8',
                           env=dict(os.environ, MAP_DRIFT_DEBUG='1'))
        self.assertEqual((r.stdout, r.returncode), ('', 0))
        self.assertIn('JSONDecodeError', r.stderr)


class CodeRoot(TempRepo):
    def test_env_fallback_for_separate_knowledge_base(self):
        # 知識庫 repo 的頂層目錄對不上 map 寫的路徑，才退回環境變數指定的程式碼 repo
        kb = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, kb, ignore_errors=True)
        os.mkdir(os.path.join(kb, '.git'))
        os.mkdir(os.path.join(kb, 'notes'))
        mp = os.path.join(kb, 'notes', 'doc-map.md')
        with open(mp, 'w', encoding='utf-8') as f:
            f.write('`src/a.py` `src/gone.py`')
        r = subprocess.run([sys.executable, SCRIPT, '--hook'], capture_output=True,
                           input=json.dumps({'tool_input': {'file_path': mp}}),
                           encoding='utf-8',
                           env=dict(os.environ, MAP_DRIFT_CODE_ROOT=self.dir))
        self.assertIn('src/gone.py', r.stdout)
        self.assertNotIn('src/a.py\\n', r.stdout)


class FullMode(TempRepo):
    def run_full(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmd.run_full(self.dir, None)
        return buf.getvalue()

    def test_zero_maps_does_not_claim_all_exist(self):
        out = self.run_full()
        self.assertIn('沒有檢查任何項目', out)
        self.assertNotIn('所有 map 引用的路徑都存在', out)

    def test_reports_missing_and_clean(self):
        self.touch('a-map.md', '`src/a.py`')
        self.touch('b-map.md', '`src/gone.py`')
        out = self.run_full()
        self.assertIn('找不到 : src/gone.py', out)
        self.assertIn('2 支 map', out)


def find_bash():
    """找可用的 bash。Windows 的 PATH 上常是 WSL 的 bash.exe（不吃 Windows 路徑），
    所以從 git 的位置往上找 Git 附的 Git Bash；非 Windows 直接用 PATH 上的 bash。"""
    if os.name != 'nt':
        return shutil.which('bash')
    git = shutil.which('git')
    d = os.path.dirname(os.path.abspath(git)) if git else None
    while d and os.path.dirname(d) != d:
        for rel in (('usr', 'bin', 'bash.exe'), ('bin', 'bash.exe')):
            cand = os.path.join(d, *rel)
            if os.path.isfile(cand):
                return cand
        d = os.path.dirname(d)
    return None


BASH = find_bash()


@unittest.skipUnless(BASH, '需要 bash（Windows 需安裝 Git Bash）')
class Launcher(unittest.TestCase):
    def run_launcher(self, path_dirs, *args):
        env = dict(os.environ, PATH=os.pathsep.join(path_dirs))
        return subprocess.run([BASH, LAUNCHER.replace('\\', '/'), *args], capture_output=True,
                              encoding='utf-8', env=env, input='')

    def fake_bin(self, name, script):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        p = os.path.join(d, name)
        with open(p, 'w', newline='\n') as f:
            f.write('#!/bin/sh\n' + script + '\n')
        os.chmod(p, 0o755)
        return d

    def test_skips_broken_stub_and_uses_working_python(self):
        # 模擬 Windows 的 Store 假捷徑：存在於 PATH、但一執行就失敗
        stub = self.fake_bin('python3', 'echo "Python was not found" >&2; exit 49')
        real = self.fake_bin('python', 'exec "%s" "$@"' % sys.executable.replace('\\', '/'))
        r = self.run_launcher([stub, real] + os.environ['PATH'].split(os.pathsep),
                              '-c', 'print(1+1)')
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), '2')
        self.assertNotIn('not found', r.stderr)

    def test_no_python_at_all_is_silent_exit_0(self):
        stub = self.fake_bin('python3', 'exit 49')
        r = self.run_launcher([stub] + [d for d in ('/usr/bin', '/bin') if os.path.isdir(d)],
                              '-c', 'print(1)')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '', ''))


if __name__ == '__main__':
    unittest.main()
