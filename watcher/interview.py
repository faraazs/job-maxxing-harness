"""Interview-style signals in posting text."""
import re

INTV = {
 "take-home": r"take[- ]?home|takehome|home assignment|async(hronous)? (exercise|assignment|project|challenge)",
 "pair programming": r"pair[- ]programming|pairing (session|interview|exercise)|pair (with|on)[^.]{0,40}(interview|exercise|problem)",
 "work trial / paid trial": r"work trial|paid trial|trial (day|week)|super ?day|paid (project|day|work sample)|work sample",
 "practical/real-world exercise": r"practical (exercise|coding|interview|assessment|problem|session)|real[- ]world (problem|exercise|scenario|task)|technical exercise|coding exercise|hands-on exercise|working session|realistic (problem|task)",
 "case study / presentation": r"case study|case interview|case exercise|(give|deliver|prepare) a (short )?presentation|presentation (round|interview|exercise)|mock (demo|call|discovery)|demo (round|exercise|interview)|role[- ]?play",
 "system design": r"system design (interview|round|session|discussion|exercise)|architecture (interview|discussion|round)|design (interview|round)|technical design (interview|round|discussion)",
 "live coding": r"live[- ]coding|live coding|whiteboard",
 "assessment vendor named (HackerRank/CodeSignal/Codility/Karat/CoderPad)": r"hackerrank|codesignal|codility|\bkarat\b|coderbyte|testgorilla|hirevue|coderpad|codepair",
 "anti-LeetCode statement": r"no leetcode|not leetcode|leetcode grinding|no (brain ?teasers|trick questions|whiteboard(ing)?)|without (leetcode|whiteboard)|(don'?t|do not|won'?t|never) (do|ask|use|give)[^.]{0,30}(leetcode|algorithm puzzles|brain ?teasers|trivia)|instead of (leetcode|algorithm)",
 "LeetCode-style named (not negated)": r"leetcode|data structures and algorithms|\bdsa\b|algorithm(ic)? (round|interview|question|challenge)",
 "AI allowed in interview": r"(you|candidates?)('re| are| is)? (welcome|encouraged|free|allowed|permitted|able) to use (ai|llms?|claude|chatgpt|cursor|copilot|any (tools|resources))|(use|using) (of )?(ai|llms?|claude|cursor|copilot)[^.]{0,30}(is|are) (allowed|encouraged|welcome|expected)|candidate ai guidance|ai[- ](assisted|enabled|native) (interview|coding interview|coding round)|bring your (own )?(ai|tools)",
 "AI banned in interview": r"(not|no|never) (be )?(permitted|allowed) to use (\bai\b|llms?|chatgpt)|without (the use of |using )?(\bai\b|llms?|chatgpt|generative ai)( tools| assistants)?|(prohibit|\bban)[^.]{0,30}(\bai\b|chatgpt|llms?\b)",
}
INTR = {k: re.compile(v, re.I) for k, v in INTV.items()}
LEETCODE = ["LeetCode-style named (not negated)", "assessment vendor named (HackerRank/CodeSignal/Codility/Karat/CoderPad)"]
ANTI = "anti-LeetCode statement"
PRACTICAL = ["take-home", "pair programming", "work trial / paid trial", "practical/real-world exercise", "case study / presentation"]


def interview_signal(text):
    t = text or ""
    anti = bool(INTR[ANTI].search(t))
    if not anti and any(INTR[k].search(t) for k in LEETCODE):
        return "leetcode"
    if any(INTR[k].search(t) for k in PRACTICAL):
        return "practical"
    return None
