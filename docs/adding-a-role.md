# Adding a role

## From the app

**Profile > Add a role > My role is not in the list** (or the same option on the first start). JobPilot writes a small file
in `%LOCALAPPDATA%\JobPilot\roles`. You can edit it with Notepad; changes are read when the app starts.

## As a contribution

A role is one file in [`backend/app/catalog/roles`](../backend/app/catalog/roles). For example, `nutritionist.toml`:

```toml
name = "Nutritionist"
family = "health"
titles = ["nutritionist*", "nutricionista*", "dietista*"]
exclude = ["sales*", "veterinar*"]
searches = ["nutritionist", "nutricionista"]
skills = ["Clinical Nutrition", "Meal Planning"]
```

| Field | Meaning |
|---|---|
| `name` | Shown in the app |
| `family` | A group from [`shared.toml`](../backend/app/catalog/shared.toml). Add one if none fits |
| `titles` | Words that name the role in a job title |
| `searches` | What to type in a job board's search box. Keep it to one or two |
| `skills` | Suggested on the first start. Each must be in [`skills.toml`](../backend/app/catalog/skills.toml) |
| `exclude` | Titles with these words are not this role |
| `exclude_sets` | The same, with a list from `shared.toml` |
| `needs` | At least one of these skills must be in the ad. For titles that are too broad, such as "Backend Engineer" |
| `stack` | For programmers: a title that names another technology is not this role |
| `[related]` | Broader `titles` that count less, if the ad has all of `needs_all` and none of `not_titles` |
| `experimental` | `true` shows a note that it needs more testing |

### How to write words

- Lower or upper case, accents and endings such as `ingeniero/a` do not matter.
- A space also matches a hyphen or nothing: `back end` finds "back-end" and "backend".
- `*` stands for any letters: `nutricionist*` finds "nutricionistas".
- `...` stands for anything in between: `ai ... engineer` finds "AI Platform Engineer".
- Use both English and Spanish. Spanish companies use both.

### Test it

Add your role to `test_titles_of_each_role` in
[`backend/tests/test_catalog.py`](../backend/tests/test_catalog.py) with real job titles, and to the next test with titles
that look right but are not. The tests fail if a role has none.
