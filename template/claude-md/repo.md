<!-- One repo (<repo>/CLAUDE.md): rules for this codebase that a careful reader could not guess from the code. Not the file tree, the stack or commands the README already lists. -->
# <repo name>

## Run and test
- Full tests: `<command>`. Run it before handing work over. Lint: `<command>`.
- Do not run <anything that touches shared or production data>. Use `<safe alternative>`.

## Rules this code breaks easily
- <Language or toolchain limit, for example a syntax the build cannot handle.>
- <Where data access must live, for example: only in the model layer, never in controllers.>
- <How errors must be raised or returned, with one example file.>
- <How permissions are checked on every new endpoint or screen.>
- <How user-facing text is written, for example: every string is translated in all <n> locales.>
- <Style source of truth, for example: colors come from theme tokens, never hardcoded.>

## Changes that need more than code
- A new <table, schema or setting> needs <the extra step, or says it needs none>.
- A new <endpoint or screen> needs <registration, docs or tests>, as in `<example file>`.

## Review checklist
- [ ] <Check one: the rule most often missed in review>
- [ ] <Check two>
- [ ] Tests added or updated in `<test folder>`.

## Never
- Never <hard prohibition specific to this repo, for example: log secrets or tokens>.
