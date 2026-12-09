---
name: publish-cycle
description: Resume and cover-letter layout and export. Use when content is ready or a template does not fit.
---

# Publish cycle (CV Management)

Owners: resume-manager → resume content. letters-manager → cover-letter content. design-system (Design System project) → Lucent and all resume/letter templates. You pull templates read-only and never edit them.

## Flow (one ticket per publication)
1. **Open**: send `kind=task` to yourself or your own role, subject `<Company> <resume|letter>`, body = content path + template id. Keep the returned id as the ticket.
2. **De-slop**: run skill `polish` (polished-prose) over the content before fit-check. It is always on for resume-manager and letters-manager (D-35506); never skip it. If polished-prose is not installed, stop and report; never skip silently.
3. **Fit-check**: delegate (skill `delegate` (delegation-desk)) to a Haiku subagent: render content into the template, then report overflow, orphans, and fields left empty. `task_update stage=fit-check note=<1-line result>`.
4. **Doesn't fit**:
   - Content issue → revise it yourself (it's your governance). Repeat steps 2–3.
   - Template issue → `task_update stage=template-change to=role:design-system note=<exact constraint>`. Wait for its reply in the thread. Don't work around the template.
5. **Export**: delegate the export (PDF, DOCX or HTML per the template spec) to a subagent. Verify page count and fonts on the output yourself.
6. **Approve**: you are the approver for your content. `task_update state=completed note=<output paths>` sends the operator a one-line digest automatically. Ask the operator only if the content crosses a standing prohibition or you are unsure.

## Cross-owner work
A letter that must match a resume: `kind=review` to `role:resume-manager` with both paths. Its reply is advisory for letters and binding for resume content.
