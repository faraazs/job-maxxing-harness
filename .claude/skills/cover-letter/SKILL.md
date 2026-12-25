---
name: cover-letter
description: Use when writing a cover letter, or the cover-letter text for a Tsenta application, for a job posting, including hybrid or on-site roles in a relocation city (from watcher/config/places.yaml) that need a relocation line.
---

# Cover letter

A plain-text letter in the candidate's voice that adds what the résumé can't: why this company, and the story behind one result. It goes into Tsenta's `coverLetter.text` exactly as written.

**Never read `profile/bullet-examples.md`. Never call a Tsenta tool.** Facts come only from `profile/master-resume.md`, under the same rules as the résumé: `.claude/skills/resume-tailor/reference/facts.md`.

## Steps

1. Read `.claude/skills/writing-rules/SKILL.md` and follow it. If `profile/voice-sample.md` exists, read it too and write in that voice (style only, never facts).
2. Use the résumé's application folder (named per `.claude/skills/resume-tailor/reference/posting-md.md`). If it has no `posting.md` and `resume.yaml`, run the resume-tailor skill first, so the letter and résumé agree.
3. Read `posting.md`, `resume.yaml`, the facts rules above, and the master résumé's "Stories for cover letters". Choose the role first, then the story:
   - The role is the one whose work is closest to what this posting mostly is (in the example master: for an onboarding or integration posting, Fernhill Software or Tidewater Labs; for reporting or analytics, Bramble Analytics). A filled story never decides the role.
   - If that role's story slot is filled, use it. If it holds only a prompt in italics, build the story from that role's fact lines, adding context only from those lines: a "before" may only be what a line implies ("done by hand in spreadsheets"), never an invented problem.
   - Other roles' facts may appear briefly in the opening and close.
   - If no role's work is the same kind of work as the posting, don't stretch a story onto it: write a shorter letter (150–200 words) on the closest real facts.
4. Draft `cover-letter.txt` in the shape in [shape.md](shape.md). Letters go out on autopilot, and nobody reads `notes.md` before the send, so every sentence must stand without the user's confirmation:
   - Never name a gap or something the candidate hasn't done (a tool, a domain, a years count). check.py fails it. List the gap in `notes.md` instead.
   - If a sentence would need a "Check:" line (a travel or schedule commitment, a framing the master doesn't state, how the candidate would describe their own work), cut it from the letter.
5. Run `python3 .claude/skills/writing-rules/lint.py <folder>/cover-letter.txt --kind cover --min 150 --max 400`. Fix every FAIL; resolve each WARN or keep it only if the phrase carries a fact.
6. Add a `## Cover letter` section to `notes.md`: word count, the story used and its source line, every number with its source, and the gaps or claims you left out of the letter. check.py fails a letter without this section.
7. Run `python3 tools/render/check.py <folder>` and fix until `RESULT: PASS`. A WARN for a tool name that is the employer's own product or stack is fine; say so in `notes.md`. Any other WARN gets fixed or explained there.

## Red flags

| You're about to… | Instead |
|---|---|
| Open with "I am writing to express my interest…" | Open with the case: their need and the matching fact, by sentence two at the latest |
| Open with "Your posting asks…" or paraphrase the job ad or the company's pitch back at them ("Your platform lets…", "<Company> sells…") | Put one fact about them in the same sentence as the candidate's matching fact. The lint fails two sentences that only describe the employer |
| Lead with a story that isn't the same kind of work as the job (a marketing-analytics dashboard for a security operations job) | Write a shorter letter (150–200 words) on the closest real facts. Don't stretch |
| Write "Your posting says…", "The job description asks for…" | Say the thing itself, as a fact about them. The lint fails a second mention of the posting |
| Announce a point before making it ("The part of this role I'd most like to own is…", "The step that made it hold was…") | Make the point. The lint fails a second setup |
| Put a tool the candidate hasn't used in a sentence about their own work ("I built … in HubSpot") | Keep the employer's tools in sentences about the employer. check.py fails the claim |
| Write "I haven't used X" or ask about a tool the candidate lacks | Leave it out of the letter and list it in `notes.md` |
| Promise travel, a schedule, or a framing the master doesn't state ("I can travel to customer sites", "we treated it as a product") | Cut it: no line in the letter waits on the user's confirmation |
| Tell a filled story because it's written, when another role fits the posting better | Build the story from the better-fitting role's fact lines |
| Add a number, a client count, a tool or "N years" not in the master résumé | Leave it out; the scripts fail it anyway |
| Close with "I'm confident I'd be a great fit" or "welcome the opportunity" | Logistics, or one plain question the candidate needs answered to start the work, and at most one thanks |
| Explain a gap between roles or a reason for leaving | Not without the user's words; flag it in `notes.md` |
