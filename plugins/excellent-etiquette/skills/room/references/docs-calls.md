# room: docs-tool calls

Names are the docs connector's tools: guide, create, read, query, update, batch. Load `guide` topics
`topic.comments` and `topic.suggestions` before the first check; the guide wins where it differs from this page.
`C` = the doc container `{"kind":"project","id":<doc id>}`.

| Step | Call |
|---|---|
| New doc | create the doc (title only), then write the note and source text into its tab |
| New comments | `query(object="utterance", container=C, payload={"under":{"object":"project","id":<doc id>},"afterSeq":<last seq>})`; page until no rows |
| One thread | the same with `"under":{"object":"utterance","id":<root id>}` |
| Who wrote | `actor.principal` (identity), `actor.guest` or `actor.via` = outside person, `actor.self` = the operator |
| Reply | `create(object="utterance", container=C, payload={"value":{"parent":{"object":"utterance","id":<root id>},"body":<text>}})` |
| Suggest an edit | `update(ref=<body>, engine="prose", container=C, payload={"suggest":true,"ops":[...]})`; one change, one card |

- Always send `"suggest":true` on any change to the doc's words after `open`. Without it the doc is edited directly.
- A suggestion refused: reply that the change could not be proposed; never fall back to a plain edit.
- Do not accept, reject or resolve anything unless the operator asks in chat.
