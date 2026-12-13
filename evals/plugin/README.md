# AEGIS as a Claude Code plugin: tests (AEGIS-024, AEGIS-025)

The repository root is the plugin `aegis` and its own marketplace
`aegis-core` (`.claude-plugin/`). The manifest points at the existing
`.claude/skills/` and `.claude/agents/ux-persona.md`, so nothing is copied.

Since AEGIS-025 the plugin has no hooks. In a repo that the bootstrap had
set up, such as aegis-core, the plugin's copy only ran the same guard a
second time. The hooks come from the bootstrap prompt or
`tools/install_hooks.py`, and live in the repo.

## Tests

```bash
python evals/plugin/test_plugin.py
claude plugin validate .
```

The tests check that the manifest's paths exist, that it declares no hooks,
that the marketplace lists the repo root as `aegis`, and that
`claude plugin validate` passes for the plugin and the marketplace. The one
warning, "No version specified", is deliberate: without a version, every
commit is an update.

## Live check, AEGIS-024 (2026-10-22, Claude Code 2.1.295, Windows, Git Bash)

History: this ran while the plugin still had hooks. A fresh repo with no
AEGIS files of its own except ticket `HK-001` (`src/` allowed), then one
`claude --plugin-dir <this repo> -p --model haiku --permission-mode
acceptEdits` session:

| Step | Result | Checked on disk |
|---|---|---|
| Write tool, `outside.txt` | blocked: "outside the allowed_areas of ticket HK-001" | file absent |
| Write tool, `src/inside.txt` | allowed | file present |
| Skills listed | `aegis:design-track`, `aegis:ux-test`, `aegis:validate`, `aegis:write-ticket` | n/a |
