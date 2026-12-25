# What's in the repo

Back to the [README](../README.md).

| Path | What it is |
|---|---|
| `watcher/` | The watcher service: pollers, rules, ranking, the tailoring queue, the Tsenta submitter, alerts and its HTTP API |
| `watcher/config/` | Your settings: `watcher.yaml` (caps, sources, alerts), `places.yaml` (home and cities), `lanes.yaml` (job titles) |
| `profile/` | Your master résumé, the facts file built from it, and your saved answers to form questions |
| `resumes/base/` | Your Tsenta profile template and one base résumé per role type |
| `AGENTS.md` | The rules every agent follows here. `CLAUDE.md` imports it, and `.gemini/settings.json` points Gemini CLI at it |
| `.claude/skills/` | `setup`, `resume-tailor`, `cover-letter`, `intro-message`, `writing-rules` and the Claude-only `master-board`. `.agents/skills/` links to them for Codex and Gemini CLI |
| `tools/render/` | Renders résumé PDFs and checks each one against your master résumé |
| `tools/tailor/` | Drives one tailoring batch |
| `tools/worker/` | The worker that tailors batches on your own machine or in GitHub Actions, and how it runs each agent |
| `tools/cloud/` | The prompts for tailoring, discovery, follow-ups and form questions, and the claude.ai routine setup |
| `tools/watcher/` | Sign-in helpers for Tsenta and Gmail, and optional Mac readers for LinkedIn and Wellfound |
