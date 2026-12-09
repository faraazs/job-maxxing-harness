# Folder name and posting.md

## Folder

`applications/<YYYY-MM-DD>-<company>-<role-slug>/`
- Date: today. Company: lowercase, hyphens, no "Inc." (`brightloom`, `mossline`).
- Role slug: the posting title in lowercase with hyphens, after dropping anything in brackets or parentheses and any trailing region or location after " - " (`Solutions Engineer [Pre and Post-Sales] - Mid-Market` → `solutions-engineer-mid-market`; `Solutions Engineer - U.S. and Canada` → `solutions-engineer`). At most six words.
- If the folder already exists for a different posting, add `-2`.

## posting.md

Exactly this header, then the full posting text as used. `check.py` reads the Location, Workplace type and Structured comp lines.

```markdown
# <posting title as written>

- **Company:** <name>
- **URL:** <url>
- **Pay range:** <as posted, e.g. $120K – $145K • Offers Equity>
- **Location:** <as posted, e.g. Boston Hybrid | US Remote>
- **Workplace type:** <Remote | Hybrid | OnSite | not stated>
- **Published:** <date if shown, else "not shown">
- **Structured comp:** <the ATS JSON if you have it, else "none">

## Posting text

<full text>
```
