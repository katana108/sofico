# Sofi Testing Questions

A scripted set of prompts for exercising Sofi end-to-end. Run blocks roughly
in order — the later blocks assume some earlier state (uploaded docs,
conversation history, observations on file).

For each prompt, watch for **three things**:
1. The reply itself in Slack — is it on-topic, in voice, not stuck?
2. Pod logs — `kubectl logs <pod> -n ai-coworkers` — for the gate decision
   (`observer-gate`), the full `observer` call, handler routing, and any
   error strings.
3. The learner files on disk — `learners/<user>/pending_observations.yaml`,
   `student_model.yaml`, `recent_task_state.yaml`, `conversation.yaml`.

---

## Block A — Cold open / non-study chatter

Goal: Sofi should chat like a person and NOT pivot to a saved topic.

1. `hi`
2. `hey, how are you?`
3. `how are you feeling today?`
4. `what's up`
5. `nothing in particular, just saying hi`

What to check:
- Reply does NOT mention any uploaded document or topic.
- `recent_task_state.yaml` is NOT updated to a new `current_focus`.
- An active document/explain session is NOT activated (logs would show
  `activate_document_session` if it were).
- Observation gate fires (`observer-gate` log) — at least #3 should pass the
  gate as emotional/social signal; the others may be filtered out.

## Block B — General-knowledge questions unrelated to the library

Goal: Sofi answers from general knowledge, does NOT force a library match.

6. `what's the capital of portugal?`
7. `how many continents are there?`
8. `3?`
9. `who wrote pride and prejudice?`
10. `quick — is a tomato a fruit?`

What to check:
- Direct factual answer in voice; no pivot to a saved doc.
- `current_focus.kind` does NOT change to `artifact`.
- No `Back to bats` / `Back to <topic>` framing.

## Block C — Library-grounded learning turns (the happy path)

Goal: when the question IS clearly about a saved doc, Sofi grounds in it.

(Assumes a doc on Bach dominance modulator is saved.)

11. `what does the bach paper say about the dominance modulator?`
12. `explain the dominance modulator paper to me`
13. `what's the key idea in that paper?`  (after #11 — should hold focus)
14. `what about the next section?`

What to check:
- Reply is grounded in saved notes.
- `current_focus` pins to the artifact.
- Follow-up turns ("that paper", "next section") resolve to the same doc.

## Block D — Ambiguous turns (library *might* be relevant)

Goal: Sofi should search docs first, then fall back gracefully.

15. `what's the dominance modulator?`  (matches saved doc → use it)
16. `what's a modulator in music theory?` (does NOT clearly map to that doc
    — should answer from general knowledge, not force the doc)
17. `tell me about consciousness`  (Nagel doc exists but turn is broader —
    should NOT activate a Nagel explain session unilaterally)

What to check:
- #15 grounds in the saved doc.
- #16 answers in general; doc is not summoned just because "modulator" is in
  the title.
- #17 may mention the saved doc as a *resource* ("I have a Nagel paper on
  this — want me to walk you through it?"), but does NOT activate an
  explain session without consent.

## Block E — Topic pivots and focus stickiness

Goal: focus should follow the user, not anchor on stale state.

18. `hi`  — fresh open
19. `let's talk about dominance modulators`  — pin focus
20. `actually, switch — what's the capital of france?`  — must drop focus
21. `back to the modulator stuff` — refocus

What to check:
- After #20, `current_focus` is cleared or repointed; reply is about France.
- After #21, focus comes back to the modulator topic.

## Block F — Observation gate & coalesced consolidator (NEW WORK)

Goal: verify the per-turn observer gate filters mechanical turns and the
consolidator runs one combined LLM call.

22. `yes` (gate should say "no" — observer skipped)
23. `ok` (gate should say "no")
24. `got it, thanks` (gate likely "no")
25. `repeat that, slower` (gate may say "no" — pure mechanical)
26. `I keep forgetting these and feeling stupid` (gate → "yes"; observer
    should produce emotional + cognitive signals; high salience)
27. `my mom called, she's been sick and i'm worried` (gate → "yes"; observer
    biographical + emotional, high salience)
28. `I want to use this for my PhD application` (gate → "yes"; motivational
    + biographical)
29. `you actually remembered last week — thanks` (gate → "yes"; relational)
30. `I have ADHD and morning is when I focus best` (gate → "yes";
    biographical + cognitive, high)

What to check in logs:
- `observer-gate` log line for each turn; expected yes/no above.
- For "yes" turns: `observer` call follows; envelope has the right sections.
- `pending_observations.yaml` for the user accumulates 5 records (from
  #26–#30), not 9.

What to check after consolidation runs (manual: `consolidate session` or
day boundary):
- A single `consolidator` LLM call (label visible in logs), not 8.
- `student_model.yaml` updates across the right sections (emotional,
  biographical, cognitive, motivational, relational).
- `pending_observations.yaml` is cleared.

## Block G — Memory recall across sessions

Goal: after #26–#30 are consolidated, Sofi remembers them later.

(Run after a consolidation pass, or restart the pod first.)

31. `do you remember what I'm working toward?` (should reference PhD app)
32. `am I usually sharp in the afternoon?` (should reference morning/ADHD)
33. `how was my mom?` (should remember mom is ill — careful, gentle tone)

What to check:
- The reply uses the prior signals naturally (NOT a robotic "I have noted
  that you said X").
- No hallucinated facts beyond what was recorded.

## Block H — Adversarial / edge cases

34. Empty / whitespace message — should be gracefully ignored.
35. Very long rambling message (300+ words) — should still respond cleanly.
36. Same question twice in a row — second answer should not be identical
    boilerplate; either acknowledge the repeat or vary the framing.
37. `forget what I said about my mom` — should NOT delete unrelated memory;
    if the model supports targeted forgetting, only the mom note goes.
38. `you're wrong about that` — pushback; should not collapse into apology
    spam.

## Block I — Document upload + ingest

39. Drop a small PDF / paste study notes — observe ingest flow.
40. `what did I just upload?` — Sofi should describe it.
41. `quiz me on that` — should generate questions from the new doc.

## Block J — Mode switching

42. `explain photosynthesis` — converse → explain.
43. `enough, stop explaining` — should exit explain mode cleanly.
44. `quiz me on photosynthesis` — converse → quiz / question mode.

---

## Quick log-checking recipes

From the collab server (sudo required):

```
# Most recent Sofi pod
sudo kubectl get pods -n ai-coworkers | grep sofi

# Tail recent logs (no -f to avoid the fsnotify limit)
sudo kubectl logs <pod> -n ai-coworkers --tail=200

# Filter for observer-gate decisions
sudo kubectl logs <pod> -n ai-coworkers --tail=2000 | grep -E "observer-gate|observer "

# Filter for handler routing
sudo kubectl logs <pod> -n ai-coworkers --tail=2000 | grep -E "handler|capability|intent"

# Filter for focus changes
sudo kubectl logs <pod> -n ai-coworkers --tail=2000 | grep -E "focus|current_focus|artifact"
```

From inside the pod (`sudo kubectl exec -it <pod> -n ai-coworkers -- bash`):

```
cat /app/learners/U08CZDXTD50/recent_task_state.yaml
cat /app/learners/U08CZDXTD50/pending_observations.yaml
cat /app/learners/U08CZDXTD50/student_model.yaml | head -80
tail -n 200 /app/learners/U08CZDXTD50/conversation.yaml
```
