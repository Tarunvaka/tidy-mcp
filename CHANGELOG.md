# Changelog

All notable changes to tidy-mcp are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Excel and PowerPoint files can now be named using text from the first worksheet or the slides.

### Fixed

- File paths in tool schemas are plain strings, so MCP clients no longer warn about an unknown "path" format.

## [0.1.1] - 2026-10-29

### Fixed

- MCP clients such as Claude Code rejected `plan_tidy`, `scan_folder` and `find_duplicates` results because timestamps had no timezone. All timestamps are now timezone-aware.

## [0.1.0] - 2026-10-19

First release. Install from GitHub with `uv tool install git+https://github.com/Tarunvaka/tidy-mcp`.

### Added

- `tidy plan / apply / undo / dupes` CLI with a preview table, progress bar and confirmation before applying.
- MCP server (`tidy-mcp`) with `scan_folder`, `describe_file`, `plan_tidy`, `apply_plan`, `undo` and `find_duplicates`.
- Local naming and sorting with Ollama: `qwen2.5:7b` for documents and code, `qwen2.5vl:7b` for images.
- Reads PDFs, Word files, text and code; uses photo EXIF dates.
- Duplicates and installers older than 30 days go to `_tidy_trash/`. Nothing is ever deleted.
- Every applied plan can be undone.
- Config file at `~/.tidy/config.toml`: models, file limit, ignore patterns, folder rules, parallel workers.
- Answer cache, so re-running on the same files is instant.

### Safety

- Plans are dry runs. Files only move after an explicit apply.
- Only the top level of the chosen folder is touched. Hidden files and symlinks are skipped.
- Property-based tests check that no file escapes the allowed folders, nothing is lost, and undo restores everything.

[Unreleased]: https://github.com/Tarunvaka/tidy-mcp/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/Tarunvaka/tidy-mcp/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Tarunvaka/tidy-mcp/releases/tag/v0.1.0
