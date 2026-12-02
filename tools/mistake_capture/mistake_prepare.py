"""mistake_prepare: the single call site for items 2 and 3 (mcp_server.py harness_record, before h.record). Depends on: mistake_schema, mistake_pointer.
Interface: prepare(tags, body, model, session_id, projects_dir=None) -> body. Not a mistake record: returns body unchanged. A mistake record with a problem:
raises MistakeRefused (its text lists every problem). Otherwise returns the body with the harness-filled Session:, Line: and Model: lines."""
import mistake_schema, mistake_pointer


class MistakeRefused(Exception):
    pass


def prepare(tags, body, model, session_id, projects_dir=None):
    if not mistake_schema.is_mistake(tags):
        return body
    probs = mistake_schema.problems(tags, body, model)
    if probs:
        raise MistakeRefused("mistake record refused: " + "; ".join(probs))
    return mistake_pointer.stamp(body, session_id, model, projects_dir)
