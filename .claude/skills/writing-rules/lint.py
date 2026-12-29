#!/usr/bin/env python3
"""Mechanical pass of the writing-rules checklist. It catches the countable tells; the judgment
items (fact audit, read-aloud, cold reader) stay with the writer.

Usage:
  python3 .claude/skills/writing-rules/lint.py <file.txt> [--kind cover|intro|answers|resume|prose] [--min N] [--max N]

Exit 1 if any FAIL. WARN lines need a human look but don't fail.
Patterns are paraphrased from research/writing/anti-ai-prose-rules.md and research/writing/storyscope-findings.md
(see NOTICE.md).
"""
import argparse, re, statistics, sys
from pathlib import Path

# Rewrite on one sighting: AI-era vocabulary and the strong structural tells.
FLAG_ON_SIGHT = [
    r"\bdelv(e|es|ed|ing)\b", r"\btapestry\b", r"\btestament\b", r"\bpivotal\b", r"\bunderscor(e|es|ed|ing)\b",
    r"\bshowcas(e|es|ed|ing)\b", r"\bboasts?\b", r"\bgarner(ed|s)?\b", r"\bintricat(e|acies)\b",
    r"\bmeticulous(ly)?\b", r"\bvibrant\b", r"\brealm\b", r"\blandscape\b", r"\binterplay\b", r"\bbolster(ed|s)?\b",
    r"\bgroundbreaking\b", r"\bcommendable\b", r"\bversatile\b", r"\binnovative\b", r"\bmultifaceted\b",
    r"\baligns? with\b", r"\bfoster(s|ed|ing)?\b", r"\badvancements?\b", r"\bindelible\b", r"\blasting legacy\b",
    r"\b(serves|served|stands|stood|functions) as\b", r"\bvaluable insights?\b", r"\bnavigat\w+ the complexit",
    r"\bfast-paced\b", r"\bever-evolving\b", r"\bevolving landscape\b",
    r"\bstreamlin(e|es|ed|ing)\b", r"\bempower(s|ed|ing)?\b", r"\belevat(e|es|ed|ing)\b", r"\bholistic\b",
    r"\btransformative\b", r"\bimpactful\b", r"\bhoned\b", r"\badept\b", r"\bdeep dive\b", r"\bwealth of\b",
    r"\bunique (blend|combination|mix)\b", r"\bat the intersection of\b", r"\bresonat(e|es|ed)\b",
    r"\bhit the ground running\b", r"\bunlock(s|ed|ing)?\b", r"\bharness(ed|ing)\b", r"\b(to|can|could|will|we|you|i|and) harness\b",
    # sincerity and enthusiasm markers: say what the interest is in instead
    r"\b(deeply|truly|genuinely|incredibly)\b", r"\b(excited|thrilled|eager|keen) (to|about|by)\b",
    r"\bwhat (excites|draws|drew|struck) me\b", r"\bdrawn to\b", r"\bcaught my (eye|attention)\b",
    r"\bi(?: have|'ve)? (?:long |always )+admired\b",
    # structure
    r"\bplay(ed|s)? an? (pivotal|crucial|key|vital) role\b", r"\bset(ting)? the stage\b", r"\bshaping the future\b",
    r",\s*(ensuring|fostering|highlighting|showcasing|underscoring|reflecting|emphasizing|contributing to|enabling|"
    r"empowering|enhancing|driving|demonstrating|facilitating|strengthening|solidifying|positioning|maximizing)\b",
    r"\b(recognized|praised) (by|for)\b", r"\bwidely regarded\b", r"\binvolved in\b", r"\bexposure to\b",
    r"\bhere is\b", r"\bhere's the thing\b", r"\bi hope this\b", r"\bfeel free\b", r"\bcertainly!",
    r"\bi would (welcome|love|appreciate) the (opportunity|chance)\b", r"\bideal (fit|candidate)\b",
    r"\bi am confident\b", r"\bi'm confident\b", r"\bcontinued success\b", r"\bin today's\b",
    r"\b(strong|great|perfect|excellent|natural) (fit|match)\b", r"\bmakes? me an? \w+ (fit|candidate|match)\b",
    r"\bi believe (that )?my\b", r"\bcontribute to your team\b", r"\badd(ing)? value\b",
    r"\bthat's the kind of\b",
    r"\bin summary\b", r"^\s*(ultimately|overall|in conclusion),", r"\badditionally,", r"\blooking ahead\b",
    r"\bdespite (facing|the challenges|significant)\b", r"\bas you can see\b", r"\bin this letter\b",
    r"\bwhile some may\b", r"\bcould potentially\b",
    # pre-AI résumé clichés (weak writing either way; always cut)
    r"\bresults-(driven|oriented)\b", r"\bdetail-oriented\b", r"\bself-starter\b", r"\bteam player\b",
    r"\bpassionate\b", r"\bproven track record\b", r"\bresponsible for\b", r"\bduties included\b",
    r"\butiliz(e|ed|es|ing)\b", r"\bspearhead(ed|s|ing)?\b", r"\borchestrat(ed|es|ing)\b", r"\bchampion(ed|s|ing)\b",
    r"\bsynerg(y|ies)\b", r"\bbest-in-class\b", r"\bworld-class\b", r"\bcutting-edge\b", r"\bmove the needle\b",
    r"\bthink outside the box\b", r"\bseamless(ly)?\b", r"\bleverag(e|ed|es|ing)\b",
    # StoryScope (see research/writing/storyscope-findings.md): stock metaphors, trait labels, feelings told
    # through the body. Business writing needs none of them.
    r"\bnorth star\b", r"\bbridg(e|es|ed|ing) the gap\b", r"\b(in|part of) (our|my|its|their|your) dna\b",
    r"\bthe engine (of|behind|for)\b", r"\bbuil(d|t|ding) (that|the|this|a) muscle\b",
    r"\b(my|our|your|this|the) (career |professional |learning )?journey\b",
    r"\bfuel(s|ed|led|ing)? (my|our|this|that|the)\b", r"\bspark(s|ed|ing)? (my|a|an|the|this)\b",
    r"\bignit(e|es|ed|ing)\b", r"\b(lit|lights?) me up\b", r"\bat the (heart|core) of\b",
    r"\bat (its|my|their|our) (heart|core)\b", r"\bat heart\b", r"\brolled up my sleeves\b",
    r"\bi(?:'m|’m| am) an? (natural|born|lifelong|relentless|curious|creative|driven|hands-on|builder|"
    r"problem[- ]solver)\b", r"\bby nature\b", r"\bi thrive\b", r"\bi(?:'m|’m| am) (wired|someone who)\b",
    r"\bthe kind of person\b", r"\bmy heart\b", r"\bheart (raced|sank|leapt|leaped)\b", r"\bgoosebumps\b",
    # unnamed or superlative sources (avoid-ai-writing 3.42): name the source or drop the superlative
    r"\b(?:the )?(?:industry(?:'s|’s)? )?(?:best|top|leading|most trusted) (?:industry )?sources\b",
    r"\bexperts (?:say|agree|believe)\b", r"\b(?:studies|research) (?:show|shows|suggests?|has shown)\b",
]
# Ordinary words that only count at density: 2+ in one paragraph fails.
DENSITY = [
    "across", "comprehensive", "crucial", "enhance", "enhancing", "enhanced", "insights", "notably",
    "particularly", "within", "potential", "significant", "valuable", "highlights", "key", "robust",
    "critical", "vital", "dependable", "steady", "quietly", "matters", "practical", "prioritize",
    "end-to-end", "data-driven", "customer-centric", "cross-functional", "high-impact", "mission-critical",
]
# Filler that strong human letters still use now and then: one per document is a WARN, two or more FAIL.
RARE = [
    r"\bnot (just|only|merely)\b", r"\bisn'?t (just|only)\b", r"\brather than\b",
    r"\bi am writing to\b", r"\bexpress my (strong |sincere )?interest\b", r"\b(excited|thrilled) to apply\b",
    r"\bwear(ing)? many hats\b", r"\bwith great enthusiasm\b",
    r"\bmore than just\b", r"\bless about\b[^.]{1,60}\bmore about\b",
    r"\b(?:it|this|that)(?:'s| is|’s) not (?:about )?[^.;:]{1,60}[,;] (?:it|this|that)(?:'s| is|’s)\b",
    r"\b(?:it|this|that) isn(?:'|’)t (?:about )?[^.;:]{1,60}[,;] (?:it|this|that)(?:'s| is|’s)\b",
]
# StoryScope: AI states what the story meant, gives the writer a growth arc and wraps every thread up. One in a
# document is a WARN (it may carry a fact); two or more FAIL.
LESSON = [
    r"\b(?:taught|showed) me\b", r"\bi (?:learned|learnt|realized|realised|discovered) (?:that|how|early|quickly|then)\b",
    r"\bmade me (?:realize|realise|see|understand|a better)\b",
    r"\b(?:that|this)(?:'s|’s| is| was) (?:when|why|what|how) (?:i|we)\b", r"\b(?:that|this)(?:'s|’s| is| was) exactly\b",
    r"\bwhich is exactly\b", r"\bit (?:all )?(?:comes|came) down to\b", r"\bthe (?:real |biggest |key )?(?:lesson|takeaway)\b",
    r"\bever since\b", r"\bin the end\b", r"\bthe same (?:instinct|thread|approach|mindset|drive|muscle)\b",
    r"\bthat experience\b",
]
# Cover letters only. Talking about the ad instead of the work: one mention is a WARN, more FAIL.
AD_TALK = [r"\b(?:posting|job description|job ad|job listing|listing)\b"]
# Cover letters only. A staged setup that announces a point before making it ("The part I'd start with is…",
# "The step that made it hold was…", "The result?"). One is a WARN, more FAIL.
STAGED = [
    r"\bthe (?:part|piece|line|outcome|step|thing|bit|one)\b[^.?!]{0,50}\bI(?:'|’)d\b",
    r"\bthe (?:part|piece|step|thing|bit) that\b", r"\bhere(?:'|’)s (?:what|why|how|the thing)\b",
    r"\b(?:is|was|are|were) the (?:part|piece|bit) (?:of|I|I(?:'|’)ve|I(?:'|’)m)\b",
    r"\bthe (?:result|catch|answer|upshot|lesson|takeaway|kicker)[?:]", r"\bwhat (?:i|that) (?:learned|taught me)\b",
]
FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|I'd|I’m|I’ve|I’d|my|me|we|our)\b")
PLACEHOLDER = [r"\[[^\]]*\]", r"\{[^}]*\}", r"\binsert\b", r"\bTBD\b", r"\bXX+\b", r"\bX%"]


def paragraphs(text):
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def sentences(text):
    flat = re.sub(r"\s+", " ", text)
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", flat) if len(s.split()) >= 3]


def first_sentence(body):
    """A letter's first sentence after the salutation line."""
    lines = [l for l in body.strip().splitlines() if l.strip()]
    if lines and re.match(r"\s*(dear|hi|hello|to)\b", lines[0], re.I):
        lines = lines[1:]
    s = sentences(" ".join(lines))
    return s[0] if s else ""


def employer_name(body):
    m = re.match(r"\s*(?:dear|hi|hello)\s+(.+?)\s+(?:team|hiring team|recruiting team)\s*,", body, re.I)
    return m.group(1).strip() if m else ""


def employer_sentences(body):
    """Sentences whose subject is the employer ("Your platform…", "You've…", "<Company> sells…") and that carry
    none of the candidate's own facts: the posting or the company's pitch paraphrased back."""
    name = employer_name(body)
    subj = [r"your\b", r"you(?:'|’)(?:ve|re|ll)\b", r"you (?:have|are|need|want|sell|build|run)\b"]
    if name:
        subj.append(re.escape(name) + r"(?:(?:'|’)s)?\b")
    start = re.compile(r"^(?:" + "|".join(subj) + ")", re.I)
    lines = [l for l in body.strip().splitlines() if l.strip()]
    if lines and re.match(r"\s*(dear|hi|hello|to)\b", lines[0], re.I):
        lines = lines[1:]
    out = []
    for s in sentences(" ".join(lines)):
        if s.rstrip().endswith("?"):
            continue
        if start.match(s.strip()) and not FIRST_PERSON.search(s):
            out.append(s.strip())
    return out


INTRO_WORDS, INTRO_SENTENCES = (40, 90), 5


def lint_intro(body, fails, warns):
    """The note that goes with an application on a startup board: a few sentences on why them,
    with the candidate in the first one. Wellfound's "What interests you" box takes it."""
    lines = [l for l in body.splitlines() if l.strip()]
    if re.match(r"(hi|hello|dear)\b", lines[0] if lines else "", re.I):  # a chat message; a form's box has no greeting
        lines = lines[1:]
    n = len(re.findall(r"\b[\w'’$%.-]+\b", body))
    if not INTRO_WORDS[0] <= n <= INTRO_WORDS[1]:
        fails.append(f"{n} words; an intro message runs {INTRO_WORDS[0]} to {INTRO_WORDS[1]}")
    count = len(sentences(" ".join(lines)))
    if count > INTRO_SENTENCES:
        fails.append(f"{count} sentences; keep it to {INTRO_SENTENCES} at most")
    first = first_sentence(body)
    if first and not FIRST_PERSON.search(first):
        fails.append(f"the first sentence is only about the company (no I/my): {first[:90]!r}")
    if "?" in body:
        warns.append("ends or turns on a question; use a plain offer or stop on the fact")
    ads = [m.group(0) for pat in AD_TALK for m in re.finditer(pat, body, re.I)]
    if ads:
        fails.append(f"talks about the ad {ads}; write about the work itself")
    if re.search(r"[$€£]\s?\d|\bsalary\b|\bvisa\b|\S+@\S+\.\w+|\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}", body, re.I):
        fails.append("carries pay, visa or contact details; an intro message has none of them")
    for s in employer_sentences(body):
        fails.append(f"sentence about the employer with none of the candidate's facts: {s[:80]!r}")


MASTER = Path(__file__).resolve().parents[3] / "profile" / "master-resume.md"
ECHO_RUN = 6  # this many words in a row, word for word, is a résumé line pasted in and not something they said
SERIES = re.compile(r"[\w'’-]+, (?!so\b|but\b|and\b|or\b|which\b|because\b|then\b|with\b|plus\b)"
                    r"[\w.'’-]+(?: [\w.'’-]+){0,2}(?:, [\w.'’-]+(?: [\w.'’-]+){0,2})*,? (?:and|or) [\w'’-]+")


def answers(text):
    """[(question, answer)] from a file with each question as a '## ' heading."""
    parts = re.split(r"^## +(.+)$", text, flags=re.M)
    return [(q.strip(), a.strip()) for q, a in zip(parts[1::2], parts[2::2]) if a.strip()]


def echoes(text, master):
    """Runs of ECHO_RUN or more words that also stand in the master résumé, longest form only."""
    def words(s):
        return re.findall(r"[a-z0-9'%$-]+", s.lower().replace("’", "'"))
    m, t = words(master), words(text)
    grams = {tuple(m[i:i + ECHO_RUN]) for i in range(len(m) - ECHO_RUN + 1)}
    out, i = [], 0
    while i <= len(t) - ECHO_RUN:
        j = i
        while j <= len(t) - ECHO_RUN and tuple(t[j:j + ECHO_RUN]) in grams:
            j += 1
        if j > i:
            out.append(" ".join(t[i:j + ECHO_RUN - 1]))
            i = j + ECHO_RUN - 1
        else:
            i += 1
    return out


def lint_answers(text, fails, warns, master=None, said=""):
    """The open questions of one form, read as a set: résumé lines pasted in, lists, and answers of one size.
    `said` is the candidate's raw reply: words of theirs that the master résumé also holds are fine."""
    qa = answers(text)
    if not qa:
        fails.append("no answers found; put each question on a '## ' line with the answer below it")
        return
    if master is None:
        master = MASTER.read_text() if MASTER.exists() else ""
    if not master:
        warns.append("no profile/master-resume.md, so résumé echoes weren't checked")
    lens = []
    for q, a in qa:
        n = len(a.split())
        lens.append(n)
        own = {tuple(r.split()) for r in echoes(a, said)}
        runs = [r for r in echoes(a, master) if not any(set(r.split()) <= set(o) for o in own)]
        if len(runs) > 1:
            fails.append(f"{q[:40]!r}: {len(runs)} runs copied from the master résumé {runs[:3]}; say it the way "
                         "the candidate would")
        elif runs:
            warns.append(f"{q[:40]!r}: copied from the master résumé: {runs[0]!r}")
        lists = SERIES.findall(re.sub(r"\s+", " ", a))
        if len(lists) > 1:
            warns.append(f"{q[:40]!r}: {len(lists)} lists {lists[:3]}; name the one thing that matters")
        if n >= 25 and not re.search(r"\w(?:'|’)(?:s|t|d|m|re|ve|ll)\b", a, re.I):
            warns.append(f"{q[:40]!r}: no contractions; say it the way they'd talk")
        if n > 120:
            warns.append(f"{q[:40]!r}: {n} words; most answers need under 120")
    long_enough = [n for n in lens if n > 15]
    if len(long_enough) >= 4 and statistics.pstdev(long_enough) < 0.3 * statistics.mean(long_enough):
        warns.append(f"answers are all about the same length {lens}; let the short ones be short")


def lint(text, kind="prose", wmin=None, wmax=None, said=""):
    fails, warns = [], []
    low = text.lower()
    for pat in FLAG_ON_SIGHT:
        for m in re.finditer(pat, low, re.M):
            ctx = text[max(0, m.start() - 30): m.end() + 30].replace("\n", " ")
            fails.append(f"tell '{m.group(0).strip()}' ... {ctx!r}")
    rare = [(m.group(0), text[max(0, m.start() - 30): m.end() + 30].replace("\n", " "))
            for pat in RARE for m in re.finditer(pat, low, re.M)]
    if len(rare) == 1:
        warns.append(f"filler '{rare[0][0]}' ... {rare[0][1]!r}; keep only if it carries a fact")
    elif len(rare) > 1:
        fails.append(f"{len(rare)} filler contrasts/stock openers {[r[0] for r in rare]}; keep at most one")
    lesson = [(m.group(0), text[max(0, m.start() - 30): m.end() + 30].replace("\n", " "))
              for pat in LESSON for m in re.finditer(pat, low, re.M)]
    if len(lesson) == 1:
        warns.append(f"stated lesson '{lesson[0][0]}' ... {lesson[0][1]!r}; end on the fact and let the reader "
                     "draw the meaning")
    elif len(lesson) > 1:
        fails.append(f"{len(lesson)} stated lessons or wrap-ups {[x[0] for x in lesson]}; keep at most one "
                     "(end on facts, not on what they meant)")
    if kind in ("cover", "intro", "answers", "prose"):
        lens = [len(s.split()) for s in sentences(text)]
        if len(lens) >= 5:
            med, long_ = statistics.median(lens), sum(1 for x in lens if x > 25)
            if med > 20 or long_ / len(lens) >= 0.3:
                warns.append(f"long sentences (median {med:g} words, {long_} of {len(lens)} over 25); Claude's run "
                             "21 to 35, people's 11 to 20: split them, one idea each")
        asides = len(re.findall(r"\([^)]*\)", text))
        if asides > 2:
            warns.append(f"{asides} parenthetical asides; keep two at most")
    for i, p in enumerate(paragraphs(text), 1):
        hits = [w for w in DENSITY for _ in re.finditer(rf"\b{re.escape(w)}\b", p.lower())]
        if len(hits) >= 2:
            fails.append(f"paragraph {i}: {len(hits)} density words {sorted(set(hits))}; rewrite it")
    for pat in PLACEHOLDER:
        for m in re.finditer(pat, text, re.I):
            fails.append(f"placeholder {m.group(0)!r}")
    if "**" in text or re.search(r"(^|\s)__\w", text):
        fails.append("markdown bold in plain text")
    if "—" in text:
        fails.append(f"{text.count('—')} em dash(es); use none (a comma, colon, semicolon or parentheses)")
    undated = re.sub(r"\b(?:[A-Z][a-z]{2} )?\d{4}\s*–\s*(?:(?:[A-Z][a-z]{2} )?\d{4}|Present)\b", "", text)
    dashes = len(re.findall(r"\s–\s", undated)) + len(re.findall(r"\w --? \w", undated))
    if dashes > 1:
        fails.append(f"{dashes} spaced hyphens or en dashes used as punctuation; the limit is 1 "
                     "(use a comma, colon, semicolon or parentheses)")
    if kind == "cover":
        body = text.strip()
        n = len(re.findall(r"\b[\w'’$%.-]+\b", body))
        if wmin and n < wmin:
            fails.append(f"{n} words; the minimum is {wmin}")
        if wmax and n > wmax:
            fails.append(f"{n} words; the maximum is {wmax}")
        if not re.search(r"[;:()?]", body):
            warns.append("only commas and periods; add a colon, semicolon or parentheses where they fit")
        lens = [len(s.split()) for s in sentences(body)]
        if len(lens) >= 5:
            in_band = sum(1 for x in lens if 8 <= x <= 20) / len(lens)
            if in_band > 0.85 or statistics.pstdev(lens) < 4:
                warns.append(f"metronomic rhythm: sentence lengths {lens}; mix short and long")
        if len(re.findall(r"^\s*i\b", body, re.I | re.M)) + len(re.findall(r"(?<=[.!?]\s)I\b", body)) > 6:
            warns.append("many sentences start with 'I'; vary the openings")
        if "thank you" in low and len(re.findall(r"thank you", low)) > 1:
            fails.append("'thank you' more than once")
        for name, pats, what in (("mentions of the ad", AD_TALK, "write about the work itself, not what the posting says"),
                                 ("staged setups", STAGED, "make the point directly")):
            hits = [m.group(0) for pat in pats for m in re.finditer(pat, text, re.I)]
            if len(hits) > 1:
                fails.append(f"{len(hits)} {name} {hits}; keep at most one ({what})")
            elif hits:
                warns.append(f"'{hits[0]}': {what}")
        mirrors = employer_sentences(body)
        if len(mirrors) > 1:
            fails.append(f"{len(mirrors)} sentences describe the employer, its product or the job without a fact of "
                         f"the candidate's {[m[:60] for m in mirrors]}; keep at most one, or join their fact to the "
                         "candidate's matching fact in one sentence")
        elif mirrors:
            warns.append(f"sentence about the employer with none of the candidate's facts: {mirrors[0][:80]!r}; "
                         "cut it or tie it to the candidate's matching fact")
        for i, p in enumerate(paragraphs(body), 1):
            n_p = len(p.split())
            if n_p > 100:
                warns.append(f"paragraph {i} runs {n_p} words; split it or cut to the facts that matter for this job")
        first = first_sentence(body)
        if first and not FIRST_PERSON.search(first):
            fails.append(f"the first sentence carries none of the candidate's own facts (no I/my): {first[:90]!r}; "
                         "open on their need and the matching fact in one sentence")
    if kind == "intro":
        lint_intro(text.strip(), fails, warns)
    if kind == "answers":
        lint_answers(text, fails, warns, said=said)
    return fails, warns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--kind", default="prose", choices=["cover", "intro", "answers", "resume", "prose"])
    ap.add_argument("--min", type=int)
    ap.add_argument("--max", type=int)
    ap.add_argument("--said", help="answers only: the candidate's raw reply, so their own words don't count as copied")
    a = ap.parse_args()
    text = Path(a.file).read_text()
    fails, warns = lint(text, a.kind, a.min, a.max, Path(a.said).read_text() if a.said else "")
    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    print("lint:", "FAIL" if fails else "PASS", f"({len(fails)} fail, {len(warns)} warn)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
