---
name: critic
description: "Use when: /critic, critique or red-team a resume, cover letter, KB entry or plan."
---

# Critic (CV Management)

Independent expert review of a career document. The critic reads; the lead judges; the operator decides. Nothing is edited without the operator's go.

## 1. Target
Accept a file path, a pasted document, or a topic/context (resume, cover letter, KB entry, plan). If none is given, ask once, then proceed.

## 2. Persona and rubric
Name the domain-expert persona that fits the target (senior technical recruiter, hiring manager in the target field, editor, etc.). Rubric:
- accuracy against sources and the KB
- claims backed by evidence
- fit to the listing
- structure and concision
- tone
- ATS readability
- consistency with cv-management standing rules (D-35506; P-ids in excellent-etiquette cv-writing, if installed)

## 3. Spawn one critic
Spawn ONE critic subagent on the same model as the lead. No model override; never Haiku. Prompt it with persona, rubric, target, and this return contract:
- Findings ranked by severity (blocker / major / minor). Each has: location, problem, evidence, concrete remedy (rewrite text where short).
- Verdict score out of 10.
- 600 words max.
- Read-only: never edits the target.

## 4. Lead check
Verify every finding against the target. Drop any that is unsupported. Apply nothing without the operator's go (cv-management edit rules).

Present the recommendation first, then a table:

| # | severity | location | problem | remedy | confidence |
|---|---|---|---|---|---|

Confidence: 🟢 verified in target, 🟡 plausible, ⚪ judgment call.

## 5. Revise and re-critique
Offer one revision pass and one re-critique. Stop after 2 rounds.

## 6. Prose
Run skill `polish` (polished-prose) on any rewritten prose before showing it. If polished-prose is not installed, stop and report; never skip silently.
