# Documentation

Single source of truth for the project. There is no issue tracker: decisions live in `adrs/`, planned work lives in `features/`.
To try the bot end to end, follow [smoke-test.md](smoke-test.md); to deploy, [deploy.md](deploy.md) and the
[deploy-checklist.md](deploy-checklist.md).

## Layout

```
docs/
├── README.md            this file: conventions + index
├── deploy.md            production deploy runbook
├── deploy-checklist.md  production deploy checklist: VM, DNS, Caddy, webhook, email, ops
├── deploy-email.md      email routing, worker and live check runbook (0002)
├── smoke-test.md        manual end-to-end check with a dev bot, live tests
├── adrs/                architecture decision records
│   └── NNNN-<slug>.md
└── features/            one folder per epic
    └── NNNN-<feature>/
        ├── README.md    epic description (uniform structure, see below)
        └── ...          free-form supporting docs: specs, designs, research
```

Every doc aims to fit within ~100 lines. If it grows longer, split it and link the parts.

## ADRs

- File name: `NNNN-<kebab-slug>.md`, numbered sequentially, never renumbered.
- An accepted ADR is not rewritten. To change a decision, add a new ADR and mark the old one `Superseded by NNNN`.
- Sections: **Status**, **Date**, **Context**, **Decision**, **Alternatives considered**, **Consequences**, **Open questions**.
- Status values: `Proposed`, `Accepted`, `Superseded by NNNN`, `Deprecated`.

| ADR | Title | Status |
|---|---|---|
| [0000](adrs/0000-tech-stack.md) | Tech stack and infrastructure | Accepted |
| [0001](adrs/0001-runtime-image-and-compose.md) | Runtime image, Compose layout and tests in Docker | Accepted |

## Features (epics)

- Folder name: `NNNN-<kebab-slug>`, numbered in the suggested implementation order. Numbers are never reused or renumbered; new epics get the next free number.
- Each `README.md` follows the same skeleton; anything beyond it is free-form.

```markdown
# <Feature name>

**Status:** Planned | In progress | Done | On hold
**Depends on:** <other features>

## Goal
## Scope
### In
### Out
## Subtasks
- [ ] ...
## Testing            (optional; required for features that call an LLM)
- [ ] ...
## Open questions
## Folder contents
| File | Description |
```

Subtasks are a checklist and are ticked off in place. Larger subtasks may get their own file in the feature folder. A feature spec, when present, lives in `spec.md` (problem, solution, user stories) and `design.md` (implementation and testing decisions, out of scope, notes).

| # | Feature | Goal | Depends on | Status |
|---|---|---|---|---|
| 0000 | [foundation](features/0000-foundation/README.md) | Skeleton, tooling, compose, config, DB, users CLI, bot runner, deploy | — | Done |
| 0001 | [links](features/0001-links/README.md) | Save links and forwarded posts, summaries, reading cards, Telegraph | 0000 | In progress |
| 0002 | [email](features/0002-email/README.md) | Save forwarded newsletters through Cloudflare Email Routing | 0001 | In progress |

Stage order: 0000 → 0001 → 0002.
