# Sofico V2 Milestones

Last updated: 2026-04-21

This file is the checkpoint map for rebuilding Sofico's control layer in small, testable steps.

Rule for this project:

- build one milestone
- stop
- test it
- record the result
- only then move to the next milestone

Runtime storage rule:

- all student material must live on the deployed pod's persistent learner storage
- production code must resolve learner data through `SOFI_LEARNERS_PATH` first
- local `learners/` data is only for development/testing unless explicitly migrated
- every memory/onboarding/artifact milestone must include a pod-like storage smoke test

Naming rule:

- user-facing product name is `Sofico`
- legacy internal names like `Sofi*` may remain temporarily where renaming would create churn
- a future cleanup slice must align docs, strings, class names, module names, and deployment labels where practical

## Milestone 1 — Orchestrator Foundation

Goal:

- create a clean orchestration subsystem in `src/orchestrator/`
- define the core data models
- define the orchestrator interface
- do not wire it into the live Slack flow yet

Target pieces:

- `CurrentFocus`
- `StudyArtifact`
- `ConversationState`
- `TurnContext`
- `OrchestratorResult`
- `SofiOrchestrator` interface/class shell

Test gate:

- code compiles
- imports work
- model shapes are readable and stable

Status:

- foundation scaffold created and tested

## Milestone 2 — Capability Wrappers

Goal:

- wrap existing capabilities behind clean orchestration-facing interfaces

First wrappers to define:

- document parsing / upload artifact creation
- explanation
- curriculum / study plan
- review / quiz

Test gate:

- wrappers can be called directly in isolation
- no behavior change to the live Slack path yet

Status:

- pending

## Milestone 1B — Teacher And Student Bootstrap

Goal:

- add a stable teacher bootstrap file
- add an explicit student model schema and persistence layer
- let the orchestrator load both before live routing exists

Target pieces:

- `src/orchestrator/bootstrap/SOUL.md`
- `src/orchestrator/student_model.py`
- `src/orchestrator/bootstrap_loader.py`
- orchestrator bootstrap loading hooks

Test gate:

- code compiles
- bootstrap file loads
- default student model loads for a learner with no file yet
- student-model save/apply APIs behave sanely

Status:

- completed

## Milestone 3 — Focus Resolution

Goal:

- teach the new layer how to decide what “this”, “it”, and “explain” refer to

Focus sources:

- active artifact
- active lesson
- active curriculum
- recent explicit topic

Test gate:

- focus resolution works on representative transcripts
- ambiguous cases return a clarification requirement instead of guessing

Status:

- pending

## Milestone 4 — Intent Routing

Goal:

- add a new orchestrator decision path that classifies each turn and selects the right capability

Important requirement:

- preserve natural conversational handling
- explicit switches must work
- ambiguous intent must trigger a short clarifier

Test gate:

- transcript-based routing tests for chat / explain / quiz / plan / upload / switch

Status:

- pending

## Milestone 5 — Slack Integration

Goal:

- route the live Slack message flow through the orchestrator
- keep old handlers behind the new control layer

Test gate:

- live Slack smoke tests
- no duplicate messages
- no stale handler traps

Status:

- pending

## Milestone 6 — Artifact-Aware Tutoring

Goal:

- make Sofi reliably aware of notes, cards, parsed documents, lessons, and review material she already has

Test gate:

- Sofi does not deny capabilities that exist
- Sofi can explain what was created from an uploaded file
- Sofi can refer to saved notes/cards/lessons as first-class objects

Status:

- pending

## Milestone 7 — Inner Continuity

Goal:

- add the first explicit inner-continuity layer for `Sofico`
- separate stable identity from conscious self-observation and offline synthesis
- keep the first version minimal and inspectable

Target pieces:

- `src/orchestrator/self_model/SELF_MODEL.md`
- `src/orchestrator/self_model/DREAMING.md`

Planned runtime behavior later:

- read self-model as part of warm-start orientation
- update self-model after meaningful sessions or check-ins
- run dreaming-lite less frequently as offline synthesis

Important constraint:

- these docs exist now as planning/spec artifacts
- they are not yet plugged into runtime behavior

Test gate:

- distinction is clear between `SOUL`, `SELF_MODEL`, and `DREAMING`
- trigger rules are explicit
- the feature is tracked in planning even before integration

Status:

- docs created; integration pending

## Cross-Cutting Slice — Sofico Name Cleanup

Goal:

- remove confusing `Sofi` vs `Sofico` naming drift across user-facing strings, docs, runtime labels, and eventually internal code identifiers

Scope:

- first pass: user-facing bot copy, planning docs, deployment labels, and README-style docs
- second pass: internal class/module names where the rename is low-risk
- keep compatibility aliases temporarily if external integrations still import old names

Test gate:

- grep/code search shows no unintended user-facing `Sofi` strings
- Slack/demo output says `Sofico`
- imports and deployment start still work after any internal rename

Status:

- future cleanup slice; not blocking current memory/orchestrator fixes

## Cross-Cutting Slice — Pod Learner Storage Contract

Goal:

- guarantee every student's memory, onboarding state, uploaded material, study artifacts, and learner profile persist on the pod-backed learner volume

Required contract:

- `SOFI_LEARNERS_PATH` is the production source of truth for learner storage
- `user_map.yaml` is the canonical mapping from platform user IDs to stable learner folders
- repo-relative learner paths are allowed only as a local fallback for development
- generated student material should not be committed unless it is deliberate fixture/test data

Test gate:

- run a pod-like smoke test with a temporary `SOFI_LEARNERS_PATH`
- include a mapped Slack-style user ID in `user_map.yaml`
- intentionally pass a wrong project root and confirm reads/writes still land in the env learner root
- restart/recreate the session and confirm the same learner is not re-onboarded

Status:

- contract added after 2026-04-21 persistence bug; continue enforcing in future memory/artifact work

## Checkpoint Log

Use this section to record each milestone outcome briefly:

- date
- what was built
- what was tested
- result
- next move

- 2026-04-13
  Built: initial `src/orchestrator/` package with `TurnContext`, `CurrentFocus`, `StudyArtifact`, `ConversationState`, `OrchestratorResult`, and `SofiOrchestrator`
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` and a direct import smoke test via `PYTHONPATH=/Users/amikeda/Smithy/sofi/src python3`
  Result: passed
  Next move: define thin wrappers around the existing explanation / curriculum / parsing / review capabilities without wiring live Slack traffic yet
- 2026-04-14
  Built: runtime teacher bootstrap path (`SOUL.md`), student model schema/persistence, and orchestrator bootstrap loading
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` and `PYTHONPATH=/Users/amikeda/Smithy/sofi/src /Users/amikeda/Smithy/sofi/venv/bin/python` smoke test for teacher-soul load plus student-model `ADD` and `UPDATE`
  Result: passed; old learner beliefs can now be marked `superseded` while the new belief becomes active
  Next move: define the first capability registry and connect the orchestrator to teacher model + student model + artifact awareness, still without live Slack routing
- 2026-04-15
  Built: full bootstrap stack loading for `SOUL.md`, `IDENTITY.md`, `TEACHING.md`, and the student model
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` and `PYTHONPATH=/Users/amikeda/Smithy/sofi/src /Users/amikeda/Smithy/sofi/venv/bin/python` smoke test validating structured default extraction from identity and teaching bootstrap files
  Result: passed; orchestrator can now load the teacher stack as runtime context rather than only the soul file
  Next move: replace the capability summary sketch with a real capability registry contract
- 2026-04-15
  Built: first real capability registry with product-level capabilities mapped to existing handlers/services
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` and `PYTHONPATH=/Users/amikeda/Smithy/sofi/src /Users/amikeda/Smithy/sofi/venv/bin/python` smoke test validating capability names and orchestrator exposure
  Result: passed; orchestrator now exposes 8 named capabilities instead of a placeholder summary
  Next move: make StudyArtifact real as a stored/indexed domain object and begin wiring capabilities to artifact awareness
- 2026-04-15
  Built: structured `teacher_model.yaml` plus the first artifact store/registry
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` and `PYTHONPATH=/Users/amikeda/Smithy/sofi/src /Users/amikeda/Smithy/sofi/venv/bin/python` smoke test validating teacher-model load and artifact creation/retrieval
  Result: passed; teacher model now has a true system view and artifacts can now be stored and queried by type/topic
  Next move: connect existing upload/curriculum outputs into the artifact store and start using artifacts in current-focus resolution
- 2026-04-15
  Built: artifact wiring for upload/curriculum outputs, reflection engine V1, first orchestrator decision loop, and stored-history vs context-view split
  Tested: `python3 -m compileall /Users/amikeda/Smithy/sofi/src` plus smoke tests for artifact registration, capability selection, reflection update generation, and context-view reduction (12 stored messages -> 8-context view)
  Result: passed; Milestone 1 is now functionally complete as the first working V2 brain foundation
  Next move: Milestone 2 should deepen memory and begin integrating the new orchestrator path into real tutoring flows
- 2026-04-20
  Built: first explicit inner-continuity docs at `src/orchestrator/self_model/SELF_MODEL.md` and `src/orchestrator/self_model/DREAMING.md`
  Tested: document review and structure review
  Result: in place as planning/spec artifacts; not yet wired into runtime behavior
  Next move: integrate self-model and dreaming-lite only after the current tutoring slice is stable enough to benefit from reflective updates
