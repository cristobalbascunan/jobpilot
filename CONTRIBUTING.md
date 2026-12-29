# Contributing

The most useful things, in this order:

1. **Roles** you know well: [how to add one](docs/adding-a-role.md).
2. **Companies** that hire in Spain and use a supported system: one line in `backend/sources.json`.
3. **Ads that are read wrongly.** Open an issue with the link and what JobPilot understood.

Please do not send collectors for sites whose conditions forbid automatic reading, or anything that applies to jobs for the
user.

## Development

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format .
```

The tests use no network and never touch your own data. To try changes without risking it, set `JOBPILOT_HOME` to another
folder, or start with `--demo`.

| Folder | What is in it |
|---|---|
| `app/catalog` | Roles and skills, as data |
| `app/collectors` | One class for each hiring system |
| `app/ai` | Reading ads, filters and scoring |
| `app/modules` | Database models and the logic around them |
| `app/api`, `app/ui` | The local API and the single page that uses it |

Never commit real job ads with people's contact details, CVs, letters or keys. A test looks for the most common cases.
