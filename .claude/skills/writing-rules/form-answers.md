# Written answers on application forms

For a form's open questions ("Tell us about something you shipped", "How do you use AI?"). Cover letters, Wellfound's box and yes/no fields have their own rules.

An answer ghostwritten from the master résumé reads as AI even when every word passes the checklist: each one gets the same tidy paragraph, the same lists and the résumé's own phrases. The candidate's rough reply already has the right order, emphasis and words. So get that first, and edit it. Don't write over it.

## Steps

1. **Split the questions.** Facts (location, start date, links, pay) come from saved answers and the rules; fill them in now. The rest are story or opinion questions.
2. **Look for their own words first**: earlier messages in the thread, `profile/voice-sample.md`, and past replies in `applications/*/said.md`. Skip any question these already cover, and ask only for the missing piece of one they half cover.
3. **Ask for the rest in one message, before drafting**, also when they've said "just fill it out": picking what to highlight is your half, and saying it is theirs. Number the questions as the form words them. Under each, name the one or two jobs from the master résumé it could be about, so they only have to talk. Say that a minute of dictation each is plenty and typos are fine. Ask for the moment, not a summary: what they saw go wrong, what they tried first, what they'd tell a friend about it.
4. **Edit their reply into the answer.** Save it first, word for word, as `applications/<folder>/said.md`.
   - Keep their order, their verbs, their hedges and their opinions. Fix spelling and grammar, cut repeats, finish half-sentences.
   - Add a fact from the master résumé only when the reader would be lost without it: what the product was, who used it. One per answer is normal.
   - Answer the question asked, then stop. If they gave two sentences, two or three sentences is the answer.
   - When their reply answers something else (the question is about the import tool, and they talk about the dashboard), ask that one question again. If no more is coming, use their story and say plainly what it's about.
   - Opinions come only from them: what they're proud of, what they trust. A question that assumes a view ("Where don't you trust AI?") isn't proof they hold it. A rule they follow isn't either: "a person approves production changes" doesn't mean "I don't trust it with production".
   - When they turn a line down, add it to `profile/voice-sample.md` under "Lines they rejected", so it doesn't come back in other words.
5. **Questions still without their words, and the form can't wait?** Leave an optional one blank. For a required one, write a stand-in of under 60 words in plain speech, and list the stand-ins in your message to them, not in the file. An unattended run holds the form.
6. **Make it sound spoken** (next section). Then **read the whole set together**, the way the reader will. Fix answers that share a shape or repeat a fact. Leave some much shorter than others.
7. **Lint**: save `applications/<folder>/answers.md` with each question as a `## ` heading and the answer below it, then run `python3 .claude/skills/writing-rules/lint.py <folder>/answers.md --kind answers --said <folder>/said.md`. It fails phrases copied from the master résumé. Fix each FAIL and WARN unless the words are the candidate's own.
8. **Show their words beside the edit** when you ask for the OK, so they can see what changed. After they send the form, save the final text over the draft. If they changed anything, add the lesson to `profile/voice-sample.md`.

## Make it sound spoken

Drafts miss in three ways: résumé prose, clipped fragments, and casual filler ("honestly", "turned out", "I'd say") the person never uses. The filler is as fake as the prose.

- **Read the examples in `profile/voice-sample.md` first**, then write next to them. Real sentences teach the voice better than a description of it does.
- **Keep their sentence if it works.** Fix the grammar and leave the rest. Prefer deleting your words to adding casual ones.
- **Every sentence needs a source** in `said.md`, or a plain fact. If you can't point to one, cut the sentence or ask.
- **Join with the words they use.** Look at how they link sentences in the voice sample, and give the reason where they'd give it. Don't open with "Probably…", "Honestly…", "I'd say…" or "What actually…" unless they did.
- **Match how they explain work, not how they chat.** Many people are more formal and precise about their work than in a chat message. Leave their own terms in; don't swap them for casual ones, even if the lint warns.
- **Say what happens, not how they feel about it**, unless they said how they feel.
- **Don't land the ending**, and don't add a second example to look thorough. Two sentences can be the whole answer.
- **Don't fake it.** No invented feeling, delay or mistake.

**No voice sample yet, or drafts keep missing?** Ask them to dictate one answer about their work, uncleaned. Edit it lightly, get their OK, then save both in `profile/voice-sample.md` as the main example. One real answer does more than another round of rules.

## What gives an answer away

| Drafted from the résumé | From the candidate |
|---|---|
| Background, then what was built, then a list of features | Starts at the answer, in a whole sentence |
| "It takes A, B and C, and D is ready to switch on" | The one feature they'd bring up |
| A second paragraph on another project, to look thorough | Stops |
| Every answer 80 to 120 words | One is 25 words, one is 110 |
| No opinion anywhere | "it was a pain to set up" |

## Example (made-up person)

Question: *What's the hardest thing you've debugged?*

They said: "oh the payroll export thing. people kept getting paid like a day late and we thought it was the bank for like a week, it was the time zone on one scheduled job being off"

**Edited:** The payroll export. People kept getting paid like a day late and we thought it was the bank for a week, but it was the time zone on one scheduled job being off.

**Too clipped:** People kept getting paid a day late. We suspected the bank for a week. It was the time zone on one scheduled job.

**Overwritten:** I led the investigation of a payment timing issue affecting employees at a client. After ruling out the bank, I identified a time zone error in a single scheduled job, corrected it, and added monitoring so it wouldn't recur.

The clipped one is accurate and still sounds written. The overwritten one also invents the monitoring.
