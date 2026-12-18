# Cover-letter shape

From `research/writing/patterns.md` Part 2 (11 pre-2023 letters that worked).

## Format

- Plain text, no header, no contact block, no date, no subject line, no bold or bullets: Tsenta's form carries the contact details.
- **Length: about 250–350 words; never under 150 or over 400.** The shortest successful letters (150–200 words) were as strong as the long ones, so shorter is fine when the facts run out. Don't pad.
- `Dear <Company> team,` (or a named person only if the posting names the hiring manager). Write the role title without brackets: "Solutions Engineer (Pre and Post-Sales)".
- Sign off `Thank you,` or `Best,` then the candidate's first and last name from `resumes/base/tsenta-profile.json`. A "Thank you," sign-off is the letter's one thanks.
- Contractions are fine; an occasional "I think" is fine. No em dashes, and at most one contrast ("not X but Y").
- The letter names the company, and its last line is the candidate's name. check.py fails a letter that names neither, since a batch writes several letters in one session.

## Four moves, in order

1. **Opening that makes the case (1–3 sentences).** Their need, in the candidate's words, and the matching fact. The first sentence must carry one of the candidate's own facts (a result, a customer type, a system they built), tied to the employer's problem, and must be impossible to send to another company unchanged. A first sentence that only describes the company, its plans or the role is wasted: don't open with "Your posting asks…", "<Company> is growing…", "The role needs…" or a paraphrase of the duties list. The reader wrote the ad. Good moves: the employer's problem as someone who has done the work ("Your customers move off legacy payroll systems, and at Fernhill Software I wrote the migration toolkit that cut their go-live from 11 weeks to 7"); or their need plus the matching credential. One short stock line naming the role is allowed but wasted. The lint fails a first sentence with no "I" or "my" in it.
2. **Why them, proven (1–2 sentences).** One specific fact about them (a customer type, a stack detail, a stated problem), always in the same sentence as the candidate's matching fact: "Your customers move off legacy payroll systems, and at Fernhill Software I wrote the migration toolkit that cut their go-live from 11 weeks to 7." Never a sentence that only describes the company, its product, its pitch or the job's duties: the reader wrote those, and a paraphrase of them is the strongest AI tell left in most letters. The lint warns on one such sentence and fails two. Don't cite the document ("Your posting says…"). Never praise ("innovative", "exciting mission"), and no enthusiasm words (excited, drawn to, genuinely).
3. **One proof story (4–6 sentences, under 100 words).** A client- or user-facing story: the problem in their terms, what the candidate built or changed, what happened after. Use one role's fact line with its own details (who it was for, the numbers it names, how the work rolled out). Method and habits beat traits. Tell it in time order and in plain sentences: no staged setup ("The step that made it hold was the rollout:", "The part I'd talk through first is…") and no one-line moral at the end of the paragraph. The letter must add something the résumé bullet doesn't say outright: the order of events, who it was for, what changed for them, taken from the same fact line.
4. **Practical close (1–2 sentences).** Logistics (relocation, start) are a complete close. Add a question only when it is one plain thing the candidate would need to know to start the work ("Which comes first for this hire: the help desk move or the CRM structure?"), never a consultant's either/or about their business ("is the fix more often in X or in Y?"). For hybrid/on-site roles in a relocation city, include one line naming the same city as the résumé's location line: "I'm relocating to <City> and can start in person two weeks after an offer" (the start answer comes from the master's Targets). Roles in the home city need no relocation line. One thanks line at most.

## Self-check

- Employer and role named correctly; no placeholders, no brackets.
- First sentence couldn't go to another company unchanged, and has the candidate in it.
- The posting is mentioned at most once; no staged setups; no em dashes.
- At least one fact that proves research into this posting, joined to one of the candidate's facts; no sentence that only paraphrases the company or the ad.
- The story is the same kind of work as the job. If no story is, the letter is shorter, not stretched.
- One proof story with a detail beyond the bullet's wording, all of it from the master résumé.
- No paragraph that only restates the résumé or the ad.
- Every number and tool traces to the master résumé.
- No sentence names a gap or needs the user's confirmation.
- Ends on logistics or one plain question, then the sign-off and the name.
