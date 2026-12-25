---
name: intro-message
description: Use when answering Wellfound's "What interests you about working for this company?" box, or writing the short note or first message that goes to a startup with an application on Wellfound or a similar startup board. Not for full cover letters or for replies to someone who already wrote.
---

# Intro message

On Wellfound the application form has one box, "What interests you about working for this company?", and the employer sees the answer next to the profile. That answer is the intro message. Three or four sentences: what about this company interests the candidate, and the work they've done that makes it true. It is not a short cover letter: no story, no list of skills, no logistics paragraph.

For a form's cover-letter field use the cover-letter skill. For a reply in an existing conversation use `tools/cloud/followup-prompt.md`.

**Never read `profile/bullet-examples.md`. Never send anything from this skill:** it writes a file, and sending follows the project's own rules.

## Steps

1. Read `.claude/skills/writing-rules/SKILL.md` and `.claude/skills/resume-tailor/reference/facts.md`. Facts about the candidate come only from `profile/master-resume.md`.
2. Read the posting and the company's own description. Pick **one specific thing about them**: who they build for, a choice they made, how they work, the problem the role owns. It must be in the text in front of you. Skip anything that fits any startup ("AI-powered", "fast-growing", "the mission"). Never guess at news, funding or a founder's background.
3. Pick **one thing the candidate did** that is the reason it interests them. A second fact is fine only when it covers a different half of the role (building and customer work).
4. Write `intro-message.txt`:
   - Sentence 1 answers the question: the specific thing, in the same breath as the candidate ("I've done…, so…", "I'd like to work on X because I…"). It can't be a sentence about the company alone.
   - Sentences 2 and 3: the matching work, in plain words, with one real detail.
   - Last sentence, optional: one plain offer, such as something they could look at together. No stock question.
   - In the form's box: no greeting and no sign-off. As a chat message or email: `Hi <First name>,` (or `Hi <Company> team,`) and the candidate's first name at the end.
5. Run `python3 .claude/skills/writing-rules/lint.py <folder>/intro-message.txt --kind intro`. Fix every FAIL and WARN.
6. Add `## Intro message` to `notes.md`: each sentence with its source line (master résumé or posting), including sentences that only join two facts.

## Rules

- 40 to 90 words, at most five sentences.
- Say the interest as a fact about the work, not a feeling. Not "I'm excited by your mission", "I love what you're building", "I've followed you for a while" or "I've used your product" (unless the master résumé says so).
- No pay, notice period, visa, address, phone or email. Relocation gets one short clause, only for an onsite or hybrid role in a city on the Targets list.
- One company, one message. If two roles there fit, write for the one applied to.
- If no work in the master résumé is close to the job, say so in `notes.md` and keep the answer to two honest sentences. Don't stretch a story.

## Example (made-up company and person)

> I've spent most of my time on rollouts where the customer had nobody technical on site, and Fernhill's clinics are in the same spot. Last year I moved a hospital group's sign-in onto a new system, from the first discovery call through the week after go-live. I wrote the setup guide their front desk still uses. I could walk you through how I'd run a first clinic visit.

## Red flags

| You're about to… | Instead |
|---|---|
| Open with praise or the company's pitch ("Fernhill is changing how clinics…") | Open with the candidate's reason |
| Answer with the résumé only, and nothing about them | Name the one thing about them; it's what the box asks |
| Use the same opening shape in every answer ("I've spent…, and X is…") | Vary it. An employer sees one, but a batch shouldn't read as a template |
| End on "Which comes first for this hire?" or "Would love to chat!" | End on the offer, or on the last fact |
| Reuse a line from another message | Rewrite it. If it still works with another company's name in it, it isn't done |
