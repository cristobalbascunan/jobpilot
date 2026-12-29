# Sources

What JobPilot reads by default, checked in December 2026. This is one person's reading of public notices, not
legal advice, and notices change. JobPilot keeps what it reads on your computer and always links to the original ad.

| Source | How it is read | Conditions |
|---|---|---|
| Greenhouse, Lever, Ashby, SmartRecruiters, Personio, Teamtailor, Workable | The public feed or API that each system offers for its customers' job boards | |
| Workday (Accenture, Babel) | The data that the careers page itself loads | Not a documented API |
| Himalayas | [Public API](https://himalayas.app/api) | Needs a visible link to Himalayas. Listings may not be passed on to other job boards |
| Jobicy | [Public API](https://jobicy.com/jobs-rss-feed) | Needs credit and a link to Jobicy |
| Minsait / Indra | Careers pages | Its [legal notice](https://careers.indragroup.com/content/Aviso-legal_ES/?locale=es_ES) allows downloading content for personal and private use |
| GFT | Careers pages | No conditions of use found. `robots.txt` allows job pages |
| Capitole | Careers pages | `robots.txt` allows everything. Its [legal notice](https://www.capitole-consulting.com/legal-notice/) forbids passing the content on to third parties |
| Hiberus, Izertis | Careers pages | **Off by default.** Both notices ([Hiberus](https://www.hiberus.com/aviso-legal), [Izertis](https://www.izertis.com/es/legal/aviso-legal)) say the content may not be used without their authorisation |
| InfoJobs | [Official API](https://developer.infojobs.net/) | Off until you add your own credentials. Only tested with simulated answers |

What comes from careers pages is never sent to the optional AI step, because that would be passing it on.

If you run one of these sites and want it removed or read differently, please open an issue.

## Adding one

A company that uses one of the systems in the first two rows can be added in **Companies** with its address, or for everyone in
[`backend/sources.json`](../backend/sources.json). For a new system, write a collector in `backend/app/collectors` and explain
in the pull request what the site's conditions say about reading it.
