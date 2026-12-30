# How it works

```mermaid
flowchart LR
  A[Company boards and job sites] -->|read| B[Collectors]
  B --> C[Read the ad: skills, salary, remote, contract]
  C --> D[Remove duplicates]
  D --> E[Rule out and score against your profile]
  E --> F[(Database on your computer)]
  F --> G[JobPilot window]
  G -->|archive, follow, notes| F
```

## Built with

| Part | Made with |
|---|---|
| Program | Python 3.13 |
| Window | pywebview, which shows a page with the Edge component included in Windows |
| Screens | One HTML and JavaScript file, [`index.html`](../backend/app/ui/index.html), without a framework |
| Between the screens and the data | FastAPI, which runs inside the app and only answers to this computer |
| Database | SQLite, a single file, through SQLAlchemy |
| Reading job boards | httpx |
| Keys | Windows Credential Manager |
| Daily search | Windows Task Scheduler |

There is no JobPilot server and no account.

## Where jobs come from

The list of sources is in [`sources.json`](../backend/sources.json), plus the companies you add in the app. A collector for each system
asks for the open jobs, in one of three ways:

- **The public feed of the hiring system** a company uses, such as Greenhouse, Lever or Personio.
- **The API of a job site**: Himalayas, Jobicy and, with your own keys, InfoJobs.
- **The company's careers pages**, when there is no feed.

[Sources](sources.md) lists them all with their conditions. A search runs when you press **Search now**, when you open the app and the last
one is more than 12 hours old, and every day at 9:00 if you turn on the daily search. The line below the menu shows how far it is.

## What happens to each job

1. Rules in the code read the ad and take out the skills, years, salary, contract, language and way of working. This is not AI. The
   optional OpenAI step only fills in what the rules miss.
2. The same job found in two places is kept once.
3. It is compared with each of your roles. What you do not accept rules it out, and the rest get a score from 0 to 100.
4. A job that is no longer online is marked as closed, and stays if you follow it.

## Where your data is

Everything is in `%LOCALAPPDATA%\JobPilot`. Paste that into the address bar of File Explorer to open it.

| What | Where |
|---|---|
| Jobs, scores, your profile, letter texts, applications and notes | `jobpilot.db` |
| Copies of the database, one a day, the last seven | `backups` |
| Folder with your CVs and other options | `settings.json` |
| Roles you added | `roles` |
| Errors, to find out what went wrong | `jobpilot.log` |
| InfoJobs and OpenAI keys | Windows Credential Manager, not in that folder |

Your CVs stay where they are. JobPilot looks at the names of the files in the folder you choose, to suggest one. If you use **Read from my
CV** in Profile, that file is read on your computer to find skills, and it is not stored or sent.

## What leaves your computer

- The requests to the job boards. Some include the job titles you search for.
- With an OpenAI key, the text of job ads, except those read from careers pages. Never your profile or your notes.

## Where to look in the code

| Folder in `backend/app` | What it has |
|---|---|
| `collectors` | One reader for each hiring system |
| `catalog` | Roles and skills, as text files |
| `ai` | Rules that read an ad, rule it out and score it, and the optional OpenAI step |
| `modules/applications` | Phases, notes and next steps |
| `workers` | The search from start to end |
| `api` | What the screens can ask for |
| `ui` | The screens |
