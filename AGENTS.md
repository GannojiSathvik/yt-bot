# Working on yt-bot

For pipeline work, start with [the resume checkpoint](docs/RESUME.md). Update it when a block is completed, including verified results and remaining work.

The project owner is a final-year BTech student learning engineering through this project. Keep the technical depth. Explain unfamiliar terms before relying on them. Start with a real failure or example, walk through how the data changes, then explain the tradeoff and how to check the result. Answer a doubt before advancing the design discussion.

Use the relevant installed pstack skills for each task. Briefly tell the user which skill you are using and why it helps with this decision. If unavailable, say so and use the underlying method. Give delegated agents the same teaching context. Have reviewers report concepts to the main agent so only one agent edits the notebook.

## Maintain the interview notebook

Before finishing a task, check whether the discussion, design, bug, experiment, or code change introduced an interview-worthy concept. A concept qualifies if it explains a project decision, a failure mode, a tradeoff, or a way to prove correctness. This includes discussion-only tasks when documentation edits are allowed. Respect explicit read-only requests.

1. Read [the notebook](docs/interview.md). Update an existing entry before adding another. Skip routine edits and vocabulary with no project example.
2. Explain what the idea means, why we need it, how it works on concrete input, what can go wrong, and how to test it. Include a short spoken answer and a likely follow-up with an answer.
3. Distinguish implemented behavior, proposed design, and verified results. Point to relevant code or evidence. Never turn a plan into an accomplishment. Update stale entries when implementation changes.
4. Keep the [pipeline design](docs/pipeline.md) aligned with accepted decisions. Mention any notebook update in the handoff. Keep secrets, private transcripts, and personal data out of examples.

Example trigger: if a shorter transcript leaves stale search results, update the reconciliation entry with the expected and actual chunk IDs. A definition alone is insufficient.
