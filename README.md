# Documentation Drift Checker

[English](README.md) | [繁體中文](README.zh-TW.md)

[Product positioning](docs/PRODUCT.md)

> Existing users should disable the old plugin before installing the renamed plugin to avoid duplicate hooks. The old `/map-drift` command was renamed to `/docs-drift`; the duplicate `commands/map-drift.md` has been removed.

**Detect stale code references in Markdown architecture documentation before AI coding agents rely on them.**

A lightweight, Git-aware Claude Code plugin: when Claude reads an architecture map, it checks whether the code paths the map mentions still exist.

## The problem

A map (architecture map, module guide, file index, whatever you call it) is a hand-written snapshot. Code changes; the map does not change by itself.

The trouble is that **a stale map raises no error**. It confidently points at a path that no longer exists, and you only find out when you hit the wall. A wrong path in code fails to compile, and a wrong path in config fails at startup. A wrong path in documentation does nothing at all.

Worse, the one who hits the wall is often the one who dutifully read the documentation first.

This plugin turns that silent failure into a warning visible at the moment of reading.

## Installation

```
/plugin marketplace add https://github.com/kuangltw/documentation-drift-checker
/plugin install documentation-drift-checker@documentation-drift-checker
```

Requirements:

- Python 3.7 or later. The launcher test-runs `python3`, `python` and `py -3` in order and uses the first one that actually works; the Microsoft Store stub on Windows is skipped automatically.
- `bash`. Git Bash is enough on Windows; nothing else needs installing.

To update, disable or uninstall, use the `/plugin` menu in Claude Code.

## Quick start

This tool only checks maps; it does not create them. Without a file whose name ends in `-map.md`, nothing is checked, and `/docs-drift` reports 0 maps. That is expected, not a malfunction.

### What counts as a map

- **The file name must end in `-map.md`** (for example `orders-map.md`). Names such as `ARCHITECTURE.md` or `map.md` are not checked; to adopt an existing document, rename it so it ends in `-map.md`.
- Write paths in **backticks** or in **table cells**.
- A path must contain a `/`, have a file extension, contain no spaces, and **its first segment must be a top-level directory that actually exists in the repository** (dot-prefixed ones such as `.claude/` count).
- Anything else is skipped silently, with no error: root-level files (such as `package.json` or `Makefile`, which have no `/`), relative forms such as `./src/x.js`, paths containing `..`, and URLs.

### Three steps

1. Create a map in your repository, for example `orders-map.md`:

   ```markdown
   # Orders module map

   - Entry point: `src/orders/create.py`
   - Pricing: `src/orders/pricing.py:120`
   - Config: `config/orders.yaml`
   ```

   A line number may follow a path (`:120`, `:44-47`); it is not part of the check. You can also ask Claude to draft one: "Write `orders-map.md` for `src/orders/`, listing the main files and what each does."

2. Let Claude read the file. If `src/orders/pricing.py` does not exist, Claude receives a reminder like this (the reminder text is currently always in Traditional Chinese):

   ```
   [map 路徑提醒] orders-map.md
   此 map 引用的 3 條程式碼路徑中，下列檔案在當前分支（main）找不到：
     - src/orders/pricing.py
   可能原因：(1) 該功能在其他分支、尚未合併到目前這支；(2) map 已過期，檔案改名或移除。
   這兩種的處理方式相反——先確認是哪一種再動手，不要直接把 map 當成錯的去改。
   ```

   In English: of the 3 code paths this map references, the listed file was not found on the current branch (`main`). Either the feature is on another branch that is not merged yet, or the map is stale because the file was renamed or removed. The two cases call for opposite actions, so find out which one it is before touching the map.

   If every path exists, nothing is shown at all.

3. Run `/docs-drift` for an audit of every map in the repository.

### Check that it works

If you are unsure the plugin is active, add a deliberately non-existent path to a map (for example `` `src/does-not-exist.py` ``) and ask Claude to read the file. Seeing a reminder like the one above means it works. Remove the line afterwards.

## Usage

**Automatic (nothing to do)**

Each time Claude reads a file whose name ends in `-map.md` with its Read tool, the references are checked once. **It speaks only when missing paths are detected; otherwise it stays silent.** Only Read triggers it; content seen through `cat` or a search tool does not.

**Manual repository audit**

```
/docs-drift
```

This lists the drift status of every map in the repository. To limit the scope, tell Claude which folder to scan.

Example output (the report labels are currently in Traditional Chinese):

```
   map                                                引用    L1缺    L2自有    L2共用
--------------------------------------------------------------------------------
X  orders-map.md                                       3      1       0       0
--------------------------------------------------------------------------------
1 支 map / 3 條引用：L1 找不到 1、L2 自有檔較新 0、L2 共用檔較新 0
```

| Column / mark | Meaning |
| --- | --- |
| `X` | Some referenced paths are missing (L1); handle these first |
| `?` | All paths exist, but own files changed after the map was written (L2); worth reviewing |
| `-` | Only "shared" files are newer; usually ignorable |
| `v` | Clean |
| 引用 (references) | How many paths this map checked |
| L1缺 (L1 missing) | Number of missing paths |
| L2自有 / L2共用 (L2 own / shared) | Number of files newer than the map. A "shared" file is one referenced by two or more maps (route tables, shared config); everyone edits these, so their changes rarely relate to any single map and they are counted separately |

Inside a clone of this repository you can also run the audit without Claude:

```bash
bash hooks/run-python.sh hooks/check_map_drift.py --full
```

That relative path only works inside a clone. If you installed with `/plugin install`, use `/docs-drift`.

## Detection scope

| Level | Meaning | Behavior |
| --- | --- | --- |
| L1 | Referenced path missing in current checkout | Automatic warning (the only level that speaks up on its own) |
| L2 | Referenced file has a newer commit than the map | Full audit only |
| L3 | Missing method or symbol | Not supported |
| L4 | Semantic drift without code changes | Not supported |

### L1 says "not found", not "the map is wrong"

These must be kept apart because **the correct actions are opposite**:

| Situation | What to do |
| --- | --- |
| The feature is on another branch, not merged into the current one | **Do not touch the map.** Switch to the right branch, or accept that it is not merged yet |
| The map really is stale (file renamed or removed) | Verify the new path, then update the map |

A real case: two "not found" paths in the same map had completely different causes.

- One existed on an **unmerged feature branch** → **the map was right; the checked branch simply lacked the merge**
- The other existed on no branch at all → it was **planned content the map described but nobody ever implemented**

**Same symptom, opposite treatment.** That is why the tool does not draw the conclusion for you.

So the reminder always shows the current branch name and lists both possibilities. **The first thing to do on seeing a reminder is to confirm which branch you are on, not to edit the map.**

To investigate:

```bash
git log --all --oneline -- <path>     # did this file ever appear on any branch?
git rev-parse <branch-name>           # for non-ASCII branch names, resolve to a commit hash first
```

> ⚠️ On some setups (Windows Git Bash), passing a branch name containing non-ASCII characters to git through shell argv fails. Resolve it to a hash with `rev-parse` and work with the hash instead.

### Why L3 is not supported

Tried and rejected: a method may be defined in a file the map does not reference, or in a directory with a different path prefix, so searching only the referenced files produced many false positives (almost all of 25 reports were wrong in testing).

**A warning that cries wolf is no warning**, so it was removed.

### L4 is the ceiling of this approach

Knowledge such as "this checkout is wired to mock data while production uses real data" or "old and new architectures coexist, the new one takes precedence" can go stale without a single character of code changing, and Git carries no signal for it. This level can only be covered by a human re-checking at the end of the work; the tool cannot help.

**So a clean run does not mean the map can be trusted. It only means the paths still exist.**

## False-positive prevention

Maps often contain not only full paths from the repository root but also "paths relative to a nearby directory" (for example `views/js/foo/bar.js`). Such a path cannot be resolved from the repository root, and validating it would produce a failure that is guaranteed to be false.

The checker therefore **discovers the actual top-level directories of the code repository** and only validates references whose first segment matches one. In one project this reduced 24 L1 reports to two, both manually confirmed. This is a case observation, not a general accuracy guarantee.

### Dot-prefixed directories are checked too

Referenced paths whose first segment is a dot-prefixed top-level directory that actually exists in the code root (for example `.claude/hooks/x.js` or `.github/workflows/ci.yml`) are checked like any other path. Only `.git` is excluded. Relative forms such as `./src/x.js` are still ignored.

## Configuration

Everything is optional; most setups need no changes. Environment variables go in the `env` block of Claude Code's `settings.json`, which affects only this tool and does not pollute the whole machine:

- Only for you, everywhere: `~/.claude/settings.json`
- Shared by the whole project: the project's `.claude/settings.json` (can be committed so the team stays consistent)
- Only for you, only in this project: `.claude/settings.local.json`

Available variables: `MAP_DRIFT_EXTS` (file extensions), `MAP_DRIFT_CODE_ROOT` (code root) and `MAP_DRIFT_DEBUG` (debugging, see "Troubleshooting" below).

### File extensions

Common source extensions are supported by default, including PHP, JS, TS, Python, Ruby, Go, Java, Rust, SQL, Vue and YAML. To narrow or extend them, set `MAP_DRIFT_EXTS` (comma- or space-separated, leading dots optional):

```json
{ "env": { "MAP_DRIFT_EXTS": "py,pyi,toml" } }
```

Arbitrary extensions are intentionally excluded: they would pull in `.md` files, `.png` files and version numbers from the map, and a wrong catch reports a path that should never have been checked. False alarms hurt more than misses, because people quickly learn to ignore the reminder, which makes the whole tool useless.

### How the code root is decided

In order:

1. Explicit `--code-root` on the command line.
2. **The Git root of the map's repository** (the default; works with zero configuration).
3. `MAP_DRIFT_CODE_ROOT`, only if the second option yields no extracted references.

Option 2 makes "map and code in the same repository" hit automatically, and it adapts to Git worktrees and nested submodules: each walks up to its own Git root, so the comparison is always against the code you are actually standing in.

**Why does the environment variable rank after the Git root?** Intuition puts the user's explicit setting first, but that breaks a more common situation: working in a Git worktree, the map inside the worktree would be compared against the main checkout the variable points to, reporting paths unrelated to the current branch. **Fixing the separate knowledge base at the cost of breaking worktrees is a bad trade.**

So it is a fallback: it applies only when a map yields no references at all using its own repository's Git root. That is exactly the signature of a separate knowledge base: the knowledge-base repository's top-level directories do not match the path prefixes written in the map, so the false-positive filter removes every reference and the check passes silently (**this silence is more dangerous than a false alarm, because it looks like "clean"**).

Only people who keep maps in a separate knowledge base need this; if the map lives in the same repository as the code, leave it alone:

```json
{ "env": { "MAP_DRIFT_CODE_ROOT": "/absolute/path/to/code" } }
```

## What it will not do

- **No automatic map edits.** It only tells you which map to re-check; updating is a human decision, because judging the new path needs business understanding, which is exactly the layer a machine cannot see.
- **No indexing or caching.** Every check asks the file system directly, so the tool cannot go stale itself.
- **Never blocks your work.** Errors are silently skipped and the exit status is always zero.
- **Automatic checks currently target only `*-map.md` files**, not arbitrary Markdown.
- **No semantic validation and no synchronization guarantee.** A clean result only means the checked paths exist.

## Troubleshooting and known limitations

**No warning at all?** First make sure there was something to check. In order:

1. Does the file name end in `-map.md`?
2. Are the paths in backticks (or in a table), with a `/` and a file extension?
3. Is the first segment of each path a top-level directory that really exists in the repository?
4. Is the file extension on the checked list (see "File extensions")?
5. Did you look at the file by some way other than Read (`cat` and search tools do not trigger it)?
6. Is Python 3.7 or later available?

If everything checks out and you still cannot tell whether it is clean or broken, set `MAP_DRIFT_DEBUG=1` (in the `env` block of `settings.json` as well). Swallowed errors are then written to stderr; the default stays silent.

Known limitations:

- **Case sensitivity:** Windows and macOS file systems are case-insensitive, so a map that writes `src/A.py` for `src/a.py` goes unnoticed there and is reported only on Linux.
- **Paths containing `..` (such as `src/../x.py`) are ignored**; nothing outside the repository is checked.
- **Reminder text is currently Traditional Chinese only.**

## Development

Tests use only the standard library:

```bash
python -m unittest discover -s tests -v
```

## License

MIT
