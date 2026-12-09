# Changelog
## 0.5.0 (2026-12-08)
- Removed the skills assess-job-with-operator and saved-job-fit-assessment (retired by the operator; both need a cv-kb folder not found on disk). 0.4.0 keeps them.
- README lists the three remaining skills.

## 0.4.0 (2026-10-07)
- New `/critic`: one same-model expert critic subagent reviews a target; lead verifies, operator approves; 2 rounds max.
- Renamed refs prose-polish -> polished-prose (README, plugin.json, publish-cycle). Requires polished-prose, crew-coordinator ≥0.13.

## 0.3.1 (2026-10-07)
- publish-cycle: skill ref stop-slop → polish (prose-polish 0.2.1; D-aa3f5).

## 0.3.0 (2026-10-06)
- N2: publish-cycle stops and reports if prose-polish is missing.
- N3: cross-refs now name skills delegate/roles (delegation-desk) and stop-slop (prose-polish).
- Renamed from parsed-job-data (D-b2c05). N2: publish-cycle requires prose-polish. N3: skill refs updated.


## 0.2.0
- publish-cycle and listings-feed moved here from agent-delegation 0.2.5 (D-35506). Cross-skill refs are now agent-delegation:delegate / :roles.
- publish-cycle: new step 2 runs stop-slop on all content (always on for resume/letters managers).


## 0.1.2
- plugin.json: `author` is now an object. The string form stopped the plugin's skills from loading.

## 0.1.1
- Remove HTML comment key from plugin.json (invalid JSON)
- Fix package root directory from parsed-job-data-test/ to parsed-job-data/
- Point to cv-kb/standing-prohibitions.md for content rules (KB reference instead of hardcoding)
- Remove operator-name examples; use generic "operator" term

## 0.1.0
- Initial plugin: saved-job-fit-assessment and assess-job-with-operator skills
