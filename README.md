# Documentation Drift Checker

[English](README.md) | [繁體中文](README.zh-TW.md)

[Product positioning](docs/PRODUCT.md)

**Detect stale code references in Markdown architecture documentation before AI coding agents rely on them.**

A lightweight, Git-aware Claude Code plugin for documentation drift detection. Code evolves; documentation may silently retain obsolete paths. This plugin surfaces missing references at read time without blocking work.

## Installation

```
/plugin marketplace add https://github.com/kuangltw/documentation-drift-checker
/plugin install documentation-drift-checker@documentation-drift-checker
```

Requires Python 3 (or Python on Windows) and Bash. Git Bash works on Windows. Existing users should disable the old plugin before installing the renamed plugin to avoid duplicate hooks. The old `/map-drift` command was renamed to `/docs-drift`; the duplicate `commands/map-drift.md` has been removed.

## Usage

Automatic: when Claude Code reads a file ending in `-map.md`, check its references. Warn only when missing paths are detected; otherwise remain silent.

Manual repository audit:

```
/docs-drift
```

Or run:

```bash
bash hooks/run-python.sh hooks/check_map_drift.py --full
```

## Detection scope

| Level | Meaning | Behavior |
| --- | --- | --- |
| L1 | Referenced path missing in current checkout | Automatic warning |
| L2 | Referenced file has a newer commit than documentation | Full audit only |
| L3 | Missing method or symbol | Not supported |
| L4 | Semantic drift without code changes | Not supported |

A missing path is not proof that documentation is wrong. It may exist on an unmerged branch, have been renamed or removed, or describe planned work never implemented. Check the current branch first. Use `git log --all --oneline -- <path>` to investigate. For non-ASCII branch names on Windows Git Bash, resolve the branch to a commit hash with `git rev-parse` before passing it to other Git commands.

L2 is a review signal, not proof of incorrect content. L3 was excluded because searching only referenced files produced excessive false positives. L4 requires human review: deployment state or architectural conventions may change without a Git signal. A clean result only indicates that checked paths exist.

## False-positive prevention

The checker discovers actual top-level directories in the code repository and only checks references whose first segment matches one. This avoids treating local relative paths as repository-root paths. In one project this reduced 24 L1 reports to two, both manually confirmed. This is a case observation, not a general accuracy guarantee.

## Configuration

### File extensions

Common source extensions are supported by default, including PHP, JS, TS, Python, Ruby, Go, Java, Rust, SQL, Vue and YAML. Override with comma- or space-separated extensions, with optional leading dots:

```json
{"env":{"MAP_DRIFT_EXTS":"py,pyi,toml"}}
```

Arbitrary extensions are intentionally excluded to reduce false positives from images, Markdown and version numbers.

### Dot-prefixed directories

Referenced paths whose first segment is a dot-prefixed directory (for example `.claude/hooks/x.js` or `.github/workflows/ci.yml`) are **not checked**. The checker only validates paths whose first segment is a non-dot top-level directory of the code root.

A map file located inside such a directory (for example `.claude/docs/effects-map.md`) is still discovered. But if all of its references start with a dot-prefixed directory, nothing remains to check, so the map is omitted from the `--full` report instead of being shown as clean. A clean or missing entry is therefore not proof that those references exist.

### Code root

Resolution order:

1. Explicit `--code-root`.
2. Git root of the documentation file (default).
3. `MAP_DRIFT_CODE_ROOT`, only if the second option yields no extracted references.

This preserves correct behavior in Git worktrees and nested submodules. For a separate knowledge-base repository, set the fallback in Claude Code settings:

```json
{"env":{"MAP_DRIFT_CODE_ROOT":"/absolute/path/to/code"}}
```

The legacy environment variable names are retained for compatibility. A separate knowledge base with unmatched path prefixes can otherwise silently produce no findings.

## Guarantees and limitations

- No automatic documentation edits.
- No indexing or caching; checks use the current filesystem.
- Non-blocking: errors are silently skipped and exit status is zero.
- Automatic checks currently target only `*-map.md` files, not arbitrary Markdown.
- No semantic validation or synchronization guarantee.

## License

MIT
