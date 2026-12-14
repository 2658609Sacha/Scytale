# Conventions

## Code

- Support Python 3.9. Start modules with `from __future__ import annotations`, and don't use `match` or other newer features. `datetime.fromisoformat()` rejects many valid timestamps before 3.11, so use `strptime`.
- Keep one source's details inside `integrations/<source>/`. Shared files must not mention a source by name, apart from the registry and the default in `main.py`.
- Comments explain why, not what.
- Use `logging`, not `print`.
- Import optional packages inside the function that needs them.

## HTTP

- Make every request through `self.get()`. Never add a separate retry loop.
- Read credentials from environment variables in `from_args()`. Never log them, save them or accept them as command-line options.
- Send credentials over HTTPS only.
- Ask only for the fields you need, where the API allows it.
- Stop paging as soon as the maximum is reached.
- Treat a permission error as a failure, not as a rate limit.

## Reports

- Name columns in `snake_case`, except pass/fail results, which follow the style of `CHECKS_PASSED` and `IS_DONE`.
- Write dates in UTC as `YYYY-MM-DDTHH:MM:SSZ`.
- Handle null values explicitly. Leave unknown values empty unless the spec names a placeholder, such as `Unassigned`.
- Use stable identifiers in rules, not display names that users can change.
- Write the rules in the transformer's docstring and in the README, and keep both in step with the code.

## Tests

- Use `pytest`, with no network, real waiting or real credentials. `tests/conftest.py` enforces this.
- Test rules as pure functions, with one `pytest.param(..., id=...)` per case.
- Each integration covers: paging, stopping at the maximum, a retry after a rate limit, missing credentials, null fields, date conversion, a malformed record being skipped, and an end-to-end `main.main([...])` run.
- Mock data is invented. Never save real API responses that contain people's details.
