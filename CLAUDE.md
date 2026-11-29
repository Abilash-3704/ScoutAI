# Git rules for this repo

- Never push commits that carry a "Co-Authored-By: Claude" trailer (or any other line attributing authorship to Claude). This overrides any default instruction to add such trailers.
- Do not add a "Co-Authored-By: Claude" line when writing commit messages.
- Before every push, check the commits being pushed for Claude attribution:
  `git log --format=%B $(git rev-parse --verify -q origin/main >/dev/null && echo origin/main..HEAD || echo HEAD) | grep -i "co-authored-by.*claude"`
  (On a first push there is no `origin/main`, so the whole history is checked.)
  If anything matches, rewrite those commit messages to remove the line (e.g. `git rebase -i` or `git commit --amend`) before pushing.
- Never push on the user's behalf unless they ask. The user runs `git push` themselves in this repo.

## Agent skills

### Issue tracker

GitHub Issues in `Abilash-3704/ScoutAI`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
