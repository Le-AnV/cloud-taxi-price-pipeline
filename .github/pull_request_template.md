## Summary
<!-- Describe what changed and why. -->

Closes #<issue_number>

## Phase & Area
- **Phase:** <!-- e.g. Phase 1 / Phase 2 / ... -->
- **Area:**
  - [ ] `etl`
  - [ ] `infra`
  - [ ] `orchestration`
  - [ ] `analytics`
  - [ ] `ml`
  - [ ] `inference`
  - [ ] `contracts` / `docs`
  - [ ] `ci` / `chore`

## Contract & Documentation Impact
- [ ] No contract boundary changed, **OR** updated `contracts/**` + `docs/data-dictionary.md` and `uv run pytest -m contract` passes.
- [ ] OpenAPI snapshot (`contracts/api/openapi.v1.json`) regenerated if FastAPI schemas or routes changed.

## Verification Checklist
- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run pytest`
- [ ] *(If `inference/frontend/**` changed)* `npm run typecheck && npm run build`
- [ ] *(If `infra/**` changed)* `terraform fmt -check -recursive infra` + `terraform validate` + `terraform plan` summary below (no secrets/account dumps)
