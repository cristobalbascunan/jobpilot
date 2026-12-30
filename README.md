# JobPilot

A desktop app that searches company job boards every day, scores each job against **your** profile and
explains why it fits or does not. It runs on your computer, has no account, and never applies for you.

![A ranked list of jobs, with the reasons for the score of one of them](docs/images/matches.png)

*The screenshots show the demo. Every company and person in it is made up.*

## What it does

- **Searches** about 25 company boards and remote-job sites, removes duplicates and closes jobs that disappear.
- **Rules out** what cannot work for you: the wrong contract, city, way of working or a salary below your minimum.
- **Scores** the rest from 0 to 100 and lists your strengths, your gaps and what to check before applying.
- **Drafts cover letters** from your own text. No AI writes them, so they cannot invent experience.
- **Follows each application** through its phases, with notes, the next step and its date.

17 roles are included: software, data, DevOps, QA, product, projects, design, marketing, finance, sales, customer
success and HR. You can [add your own](docs/adding-a-role.md) from the app, without programming.

## Is it for you?

- It looks for jobs **open to people in Spain**. Other countries need changes in the code.
- It runs on **Windows** 10 or 11.
- Most of the included companies are in technology. They also hire for the other roles, but expect fewer results.
  You can add companies from their careers page address.
- LinkedIn, Tecnoempleo and other sites that do not allow automatic reading are not searched. Paste a job from
  them in **Add a job** and it is scored like the rest.

## Install

You need [Python 3.13](https://www.python.org/downloads/) or later. In PowerShell:

```powershell
git clone https://github.com/cristobalbascunan/jobpilot.git
cd jobpilot
powershell -ExecutionPolicy Bypass -File install.ps1
```

This creates a Python environment inside the folder and a **JobPilot** shortcut on your desktop. The first time, the
app asks for your roles, skills, salary and preferences in five short steps, and then shows you around. **How it works**, at
the top of the window, opens that tour again.

To look around first with made-up data:

```powershell
cd backend
.venv\Scripts\python -m app.desktop --demo
```

## The screens

| Screen | What it does |
|---|---|
| Matches | Ranked jobs with the reasons, a cover letter draft and which of your CVs to send |
| All jobs | Everything that was read, also what has no score |
| Applications | What to do next, and the jobs you follow in each phase |
| Add a job | Score a job pasted from any other site |
| Companies | What is searched, on or off, and add a company by its careers page address |
| Profile | Roles, skills, salary, preferences and cover letter texts. It can read your skills from your CV, and suggests the ones your jobs ask for |
| Settings | Daily search, CV folder, and optional InfoJobs and OpenAI keys |

JobPilot searches when you open it, if the last search is more than 12 hours old. **Settings > Daily search** adds a
Windows task that also searches at 9:00 while the app is closed.

## From the search to the offer

Each job in Matches has three buttons below it. **Archive** takes it out of the list, **Interested** starts to follow it, and
**Already applied** does the same from a later phase. The next job then opens, so you can review the list in one go. With the keyboard,
use the arrows to move, `A`, `I` and `P` for the three buttons, and `/` to search.

A job you follow moves through *Interested, Preparing, Applied, Interviews* and *Offer*. In each one you can write notes, a contact and
the next step with its date. After you apply, a reminder is set for 7 days later. When it ends, you close it with the reason: you
accepted, they said no, they never answered or you decided not to go on.

![A followed job, with its phases, next step and notes](docs/images/follow-up.png)

## How a job is scored

| Part | Points | Question |
|---|---|---|
| Skills | 30 | How many of the skills in the ad you have, and at what level |
| Experience | 25 | Your years in the role against the years it asks for |
| Responsibilities | 15 | Does the title name your role, or only something close |
| Remote | 15 | Can you do it from Spain, in a way and place you accept |
| Salary | 10 | Against your minimum. Not counted if the ad does not state it |
| Language | 5 | Does it ask for a language you do not speak |

When the salary is not counted, its points are shared among the other parts. **Profile > Salary** can leave it out of every job.

The same job and profile always give the same number. What the ad does not say is shown as unknown, lowers the
*confidence* and moves the job down the list, but does not rule it out. Only something the ad states can do that.

The rules read ads in English and Spanish and they do make mistakes. Read the ad before you decide.

A skill used at work counts in full, one from your own projects 70% and one you have studied 40%. A skill that you do not list counts
as a gap, so keep the list complete.

![The skills in Profile, by level, with suggestions from the jobs found](docs/images/profile.png)

## Your data

- Everything is in `%LOCALAPPDATA%\JobPilot`. Keys are in Windows Credential Manager. Nothing is sent anywhere, except
  the searches themselves: job boards see the job titles you search for.
- The database is copied to `backups` once a day and the last seven copies are kept.
- With an OpenAI key (optional), the text of job ads is sent to OpenAI to fill in what the rules miss. Your
  profile is not sent, and neither is anything read from company web pages.
- To remove JobPilot: turn off Daily search and remove your keys in Settings, then delete that folder, the shortcut and
  this folder.

[How it works](docs/how-it-works.md) explains what JobPilot is built with and where each thing is read and saved.

## Sources

Each included source and the conditions it is read under are listed in [docs/sources.md](docs/sources.md). JobPilot reads
slowly, says who it is, and is meant for one person looking for a job. Please do not use it to republish job ads.

## Contribute

New roles are the most useful contribution, above all from people who know the profession. See
[CONTRIBUTING.md](CONTRIBUTING.md).

[MIT licence](LICENSE).
