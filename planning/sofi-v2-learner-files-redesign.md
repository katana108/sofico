# Sofi v2 — Learner Files Redesign

Last updated: 2026-05-09
Status: Spec — ready to implement after one open question is resolved (see end).

## Why this exists

Today Sofi has many per-learner files (`profile.yaml`, `student_model.yaml`,
`tutor.yaml`, `memory.yaml`, `pending_observations.yaml`, plus operational
state and domain-knowledge folders). Their roles overlap in confusing ways:

- `profile.yaml` and `student_model.yaml` both hold things "about the
  learner" but split arbitrarily — `motivations` exists in both, communication
  preferences live in `profile.yaml`, learning-pattern inferences in
  `student_model.yaml`.
- The new theory-of-mind pipeline (observer → consolidator → 8 ToM sections in
  `student_model.yaml`) writes deeply but is **never read** back into Sofico's
  prompts. `learner_brief_service.py` only loads the OLD sections
  (`inferred_profile`, `progress_patterns`, `relationship_memory`).
- Style asks like *"use scientific terms with definitions"* end up in
  `student_model.values`, which is a category error. They should shape Sofico's
  voice, not be filed as "values about the learner."

This redesign makes a clean three-way split:

1. **`student_profile.yaml`** (renamed from `profile.yaml`) — who the learner
   IS as a person. Personal, biographical, emotional.
2. **`student_model.yaml`** — how the learner LEARNS. Pedagogical state and
   patterns.
3. **`tutor.yaml`** — who Sofico IS for this learner. Per-learner persona,
   teaching style, and learner-requested style adjustments.

Plus a human-readable `.md` companion for every YAML, regenerated on every
update.

## Three-domain architecture

Sofi has three conceptual domains. This redesign only touches the first two.

```
TEACHER MODEL              STUDENT MODEL                DOMAIN KNOWLEDGE
─────────────              ─────────────                ────────────────
Sofico's persona-for-      What Sofi knows about        Study material itself
this-learner               this learner                 (notes, cards, lessons,
                                                        uploads, artifacts)
tutor.yaml                 student_profile.yaml
                           student_model.yaml           topics/, documents/,
                           memory.yaml                  artifacts.yaml,
                           pending_observations.yaml    study-guides/, sessions/
```

## The per-learner files after redesign

Every YAML file below has a same-stemmed `.md` companion regenerated on every
write (see "MD companions" section).

### 1. `student_profile.yaml` (renamed from `profile.yaml`)

**Purpose:** Who the learner is. Personal, biographical, inner-world.

**Sections:**

- `identity`
  - learner name, preferred form of address, gender, relevant background,
    topic-specific proficiency
  - (moves here from current `student_model.yaml.identity`)
- `biographical`
  - life context, ongoing situation, history, identity facts
  - (replaces the ToM `life_context` section currently in `student_model.yaml`)
- `interests`
  - subject interests, background knowledge
  - (already in `profile.yaml` — stays)
- `emotional_landscape`
  - emotional states, recurring affective patterns
  - (moves here from current `student_model.yaml.emotional_landscape`)
- `values`
  - what the learner cares about beyond academics
  - (moves here from current `student_model.yaml.values`)
- `self_narrative`
  - how the learner identifies, what they say about themselves
  - (moves here from current `student_model.yaml.self_narrative`)
- `unspoken`
  - inferred undercurrents (kept narrow, evidence-based)
  - (moves here from current `student_model.yaml.unspoken`)
- `metadata` (created, last_updated)

**Written by:** onboarding, reflection_engine, consolidator_service (after
reroute), direct user statements via consolidator.

**Read by:** `learner_brief_service` — must read ALL sections.

### 2. `student_model.yaml`

**Purpose:** How this learner learns. Pedagogical state.

**Sections:**

- `goals_and_constraints`
  - current priorities, study goals, preferred subjects, practical constraints
  - (already in `student_model.yaml` — stays)
- `stated_preferences_about_self`
  - explicit learner statements about how they want to learn
  - (already in `student_model.yaml` — stays)
- `motivations`
  - what drives this learner's study (curiosity, application, social, etc.)
  - (single source of truth — REMOVE from `student_profile.yaml` and from old
    `profile.yaml`. Currently duplicated.)
- `communication_preferences`
  - explanation_depth, metaphor_preferences, verbosity, theatricality, humor_style
  - (moves here from current `profile.yaml.communication`)
- `explanation_preferences`
  - chunk_size, style (examples-first, abstract-first), pacing
  - (moves here from current `profile.yaml.explanation_preferences`)
- `feedback_preferences`
  - criticism_directness, detail_level, tone, use_emojis, error_sensitivity
  - (moves here from current `profile.yaml.feedback_preferences` and `sensitivity`)
- `session_preferences`
  - interleaving_enabled, preferred_session_size, learning_level
  - (moves here from current `profile.yaml.session_preferences` and `learning_level`)
- `inferred_profile`
  - AI-inferred patterns about how this learner thinks
  - (already in `student_model.yaml` — stays)
- `progress_patterns`
  - longer-term study patterns
  - (already in `student_model.yaml` — stays)
- `limitations`
  - cognitive overload patterns, fatigue, attention boundaries
  - (already in `student_model.yaml.limitations` — stays)
- `relationship_dynamics`
  - how this learner relates to Sofico (trust, testing, dependence patterns)
  - (already in `student_model.yaml.relationship_dynamics` — stays. This is
    pedagogical because it shapes how Sofico should engage.)
- `relationship_memory` (legacy section — keep for now, deprecate when
  `relationship_dynamics` fully replaces it)
- `metadata`

**Written by:** onboarding, reflection_engine, consolidator_service, direct
user requests via consolidator.

**Read by:** `learner_brief_service` — must read ALL sections, not just the
first 5.

### 3. `tutor.yaml`

**Purpose:** Who Sofico IS for THIS learner.

**Sections:**

- `name` — the tutor's name for this learner (already exists)
- `persona` — free-form persona text, the IDENTITY layer for this learner
  (already exists; for example Anna's hacker persona)
- `teaching_style` — NEW field. Free-form text describing the per-learner
  TEACHING layer, written during onboarding and updated when the consolidator
  detects repeating learning-pattern inferences worth surfacing as teaching
  rules.
- `learner_requested_style` — NEW field. Free-form text capturing explicit
  learner asks about HOW they want Sofico to talk and teach. Examples:
  *"use more scientific terminology, but always define new terms"*,
  *"explain with metaphors first, then formal definitions"*,
  *"shorter answers, no preamble"*. This field is concatenated into the system
  prompt by `tutor_config_service` after `persona` and `teaching_style`.
- `metadata`

**Written by:** onboarding (initial values), `tutor_config_service` (when user
customizes), consolidator_service (when an observation is a style ask).

**Read by:** `tutor_config_service.resolve()` — produces the `voice_block`
that goes into every system prompt.

### 4. `memory.yaml` (role clarified, structure unchanged)

**Purpose:** The session journal — per-day prose summaries, weekly summaries,
psychological_profile snapshots.

**Sections:** session_history, weekly_summaries, psychological_profile (existing).

**Written by:** session-end reflection (per-day summaries), weekly summary job.

**Read by:** `learner_brief_service` (already reads), session_controller for
recent-session context.

This file is **not** the destination for ToM observations — those go through
`pending_observations.yaml` → consolidator → the three target files above.

### 5. `pending_observations.yaml` (unchanged)

**Purpose:** Buffer of per-turn observer envelopes. Cleared after each
consolidation pass.

**Written by:** `observation_service` (every turn).

**Read by:** `consolidator_service` (daily).

### 6. Operational state files (unchanged)

- `conversation.yaml` — recent conversation buffer
- `recent_task_state.yaml` — orchestration / current focus
- `artifacts.yaml` — domain artifact index

## MD companions

For every YAML file in {`student_profile.yaml`, `student_model.yaml`,
`tutor.yaml`, `memory.yaml`}, write a `.md` twin with the same stem
(`student_profile.md`, `student_model.md`, `tutor.md`, `memory.md`).

Properties:

- The MD is a re-rendering of the YAML, not new content. The two are always
  in sync.
- The MD is written by the SAME code path that writes the YAML. If a writer
  saves YAML, it must also render and save MD, atomically (write to .tmp,
  rename, both files at once if possible).
- The MD is for the human (the learner) to read. Tone: respectful, concise,
  evidence-backed, never clinical or invasive. See
  `src/orchestrator/student_profile/STUDENT_MODEL.md` for tone rules — apply
  the same rules to all MD companions.
- The MD format should group sections under `##` headings, with bullets per
  entry. Show the `summary` text. Optionally show `evidence` indented or
  collapsed.

A shared `markdown_renderer.py` utility module is suggested so each YAML
writer can call `render_markdown(yaml_obj)` consistently.

## The pipeline

```
EVERY TURN
──────────
user msg ──► observation_service ──► pending_observations.yaml


DAILY 01:00 UTC
───────────────
consolidator_service:
  reads pending_observations.yaml
  for each signal, routes by type:
    emotional / life_context / values / self_narrative / unspoken
        → student_profile.yaml
    motivations / cognitive (learning patterns) / limitations
    / progress / explanation prefs / communication prefs
        → student_model.yaml
    explicit style asks ("use X, define Y", "more metaphors")
        → tutor.yaml.learner_requested_style (append, dedupe)
    repeated learning-pattern inference worth surfacing as teaching rule
        → student_model.yaml (primary) AND tutor.yaml.teaching_style (mirror)
  writes YAML + MD for every file touched
  clears pending_observations.yaml


EVERY TURN (READ SIDE)
──────────────────────
learner_brief_service.build():
  loads student_profile.yaml — ALL sections
  loads student_model.yaml — ALL sections
  loads memory.yaml — recent session_history + weekly_summaries
  produces a brief block (no truncation to first-5 entries)

tutor_config_service.resolve():
  loads tutor.yaml
  composes voice_block = persona + teaching_style + learner_requested_style

session_controller._compose_recall_reply (and other prompt builders):
  system_prompt = SOUL + voice_block + learner_brief
  → LLM
```

## Code changes required

### 1. File rename

Rename `profile.yaml` → `student_profile.yaml` everywhere:

- All learner folders under `/Users/amikeda/Smithy/sofi/learners/*/profile.yaml`
- All references in code:
  - `src/services/profile_service.py` (likely the loader/saver)
  - `src/services/learner_brief_service.py` (`_load_profile`, all references)
  - `src/services/local_file_service.py` and `src/services/gitlab_service.py`
    (storage backends — both need the rename)
  - `src/orchestrator/onboarding_flow.py`
  - any tests under `sofi/tests/`
- Class rename optional but recommended: `ProfileService` →
  `StudentProfileService`. If renamed, update all imports.

### 2. Field migration between files (pure data move, no logic change)

| Field | From | To |
|---|---|---|
| `identity` | `student_model.yaml` | `student_profile.yaml` |
| `emotional_landscape` | `student_model.yaml` | `student_profile.yaml` |
| `values` | `student_model.yaml` | `student_profile.yaml` |
| `self_narrative` | `student_model.yaml` | `student_profile.yaml` |
| `unspoken` | `student_model.yaml` | `student_profile.yaml` |
| `life_context` | `student_model.yaml` | `student_profile.yaml.biographical` |
| `interests` | `profile.yaml` | `student_profile.yaml` (stays under new name) |
| `communication` | `profile.yaml` | `student_model.yaml.communication_preferences` |
| `explanation_preferences` | `profile.yaml` | `student_model.yaml` (stays under new name) |
| `feedback_preferences` | `profile.yaml` | `student_model.yaml` |
| `sensitivity` | `profile.yaml` | merge into `student_model.yaml.feedback_preferences` |
| `session_preferences` | `profile.yaml` | `student_model.yaml` |
| `learning_level` | `profile.yaml` | `student_model.yaml.session_preferences.learning_level` |
| `motivations` | `profile.yaml` AND `student_model.yaml` | `student_model.yaml` (single source of truth — drop the duplicate from profile) |
| `goals_and_constraints` | `student_model.yaml` | unchanged (stays in student_model) |
| `stated_preferences_about_self` | `student_model.yaml` | unchanged |
| `inferred_profile` | `student_model.yaml` | unchanged |
| `progress_patterns` | `student_model.yaml` | unchanged |
| `relationship_memory` | `student_model.yaml` | unchanged (legacy, deprecate later) |
| `relationship_dynamics` | `student_model.yaml` | unchanged |
| `limitations` | `student_model.yaml` | unchanged |

### 3. Update `StudentModel` dataclass and `StudentProfile` dataclass

In `src/orchestrator/student_model.py`:

- Remove from `StudentModel`: `identity`, `emotional_landscape`, `values`,
  `self_narrative`, `unspoken`, `life_context`.
- `StudentModel` keeps: `goals_and_constraints`, `stated_preferences_about_self`,
  `motivations`, `communication_preferences`, `explanation_preferences`,
  `feedback_preferences`, `session_preferences`, `inferred_profile`,
  `progress_patterns`, `limitations`, `relationship_dynamics`,
  `relationship_memory`, `metadata`.
- Update `THEORY_OF_MIND_SECTIONS` and `LEARNER_MEMORY_SECTIONS` constants
  accordingly.

Create a new `StudentProfile` dataclass and `StudentProfileStore` (parallel to
`StudentModelStore`) in a new file `src/orchestrator/student_profile.py`:

- Sections: `identity`, `biographical`, `interests`, `emotional_landscape`,
  `values`, `self_narrative`, `unspoken`, `metadata`.
- `StudentProfileStore.load(user_id) / .save(user_id, profile) /
  .apply_updates(...)` mirroring the StudentModelStore API.

### 4. Add new fields to `tutor.yaml`

Update `src/services/tutor_config_service.py`:

- Read `teaching_style` and `learner_requested_style` if present.
- `resolve()` returns a `voice_prompt` that concatenates:
  `persona + "\n\n" + teaching_style + "\n\n" + learner_requested_style`
  (with empty sections skipped).
- Provide `append_learner_requested_style(user_id, text, evidence)` and
  `append_teaching_style(user_id, text, evidence)` mutator methods that
  dedupe and append.

### 5. Update `consolidator_service.py` to fan out

Currently `consolidator_service.py` writes ALL updates to `student_model_store`
only. After redesign:

- Add `student_profile_store` and `tutor_config_service` as dependencies.
- Replace `SECTION_GUIDANCE` with three guidance maps — one per destination file.
- For each pending observation, the consolidator's per-section LLM calls now
  write to the correct store based on the destination table in "The pipeline"
  section above.
- Style-ask detection: a dedicated LLM pass over each pending observation that
  classifies whether the user's message contains an explicit style ask. If
  yes, emit text for `tutor.yaml.learner_requested_style`.
- Repeated learning-pattern detection: when an `inferred_profile` entry has
  been ADDed/UPDATEd in the same pass, also emit a one-line summary to mirror
  into `tutor.yaml.teaching_style`.

### 6. Update `learner_brief_service.py` to read all sections

In `src/services/learner_brief_service.py`:

- Add `student_profile` parameter to `build()`.
- In `to_prompt_block()`, render ALL sections from both stores. Don't
  truncate to first 5 entries; render up to ~8 per section, with the most
  recent first.
- Sections to surface in the prompt block:
  - From student_profile: identity, biographical, interests,
    emotional_landscape, values, self_narrative, unspoken
  - From student_model: goals_and_constraints, stated_preferences,
    motivations, communication_preferences, explanation_preferences,
    feedback_preferences, inferred_profile, progress_patterns, limitations,
    relationship_dynamics
  - From memory: recent_sessions, latest_weekly_summary
- Update `bootstrap_loader.py` if needed so `bootstrap.student_profile` is
  available alongside `bootstrap.student_model`.

### 7. Add MD companion writers

Create `src/services/markdown_renderer.py`:

- `render_student_profile(profile: StudentProfile) -> str`
- `render_student_model(model: StudentModel) -> str`
- `render_tutor(tutor_config: dict) -> str`
- `render_memory(memory_dict: dict) -> str`

Each renderer follows the tone rules in
`src/orchestrator/student_profile/STUDENT_MODEL.md`:
respectful, concise, evidence-backed, no clinical overreach.

In every save path (`StudentProfileStore.save`, `StudentModelStore.save`,
`tutor_config_service` save, memory save), call the renderer and write the
`.md` next to the `.yaml`. Use the same atomic-write pattern as the YAML.

### 8. Update onboarding

`src/orchestrator/onboarding_flow.py` writes initial values to:

- `student_profile.yaml` — name, identity, biographical, interests
- `student_model.yaml` — goals, stated preferences, motivations
- `tutor.yaml` — initial persona/teaching_style based on user choices

Onboarding should NOT write to old `profile.yaml` after migration.

## Migration script for existing data

Write `scripts/migrate_learner_files.py`. One-shot, idempotent.

For each folder under `/Users/amikeda/Smithy/sofi/learners/`:

1. Skip if folder has no `profile.yaml` AND no `student_model.yaml`.
2. Back up:
   - `profile.yaml` → `profile.pre-migration.yaml`
   - `student_model.yaml` → `student_model.pre-migration.yaml`
3. Read both pre-migration files.
4. Build the new `student_profile.yaml` from:
   - identity (from `student_model.identity`)
   - biographical (from `student_model.life_context` if present)
   - interests (from `profile.interests`)
   - emotional_landscape (from `student_model.emotional_landscape`)
   - values (from `student_model.values`)
   - self_narrative (from `student_model.self_narrative`)
   - unspoken (from `student_model.unspoken`)
   - metadata: created = old created or today, last_updated = today
5. Build the new `student_model.yaml` from:
   - goals_and_constraints (from old student_model)
   - stated_preferences_about_self (from old student_model)
   - motivations (prefer student_model over profile if both exist; never both)
   - communication_preferences (from `profile.communication`)
   - explanation_preferences (from `profile.explanation_preferences`)
   - feedback_preferences (merge `profile.feedback_preferences` and
     `profile.sensitivity`)
   - session_preferences (from `profile.session_preferences` +
     `profile.learning_level`)
   - inferred_profile, progress_patterns, limitations,
     relationship_dynamics, relationship_memory (from old student_model)
6. Build the new `tutor.yaml` (start from existing tutor.yaml; add empty
   `teaching_style` and `learner_requested_style` if missing).
7. Render and write all `.md` companions.
8. Delete the old `profile.yaml` (the data is now in `student_profile.yaml`).
9. Verify roundtrip by reloading the new files into the new dataclasses.
10. If verification passes, delete the `.pre-migration.yaml` backups. Otherwise
    raise and leave the backups in place.

Run on a single test learner first
(`learners/sofico_test_user/`), inspect output, then run on all learners.

## Tests

- Unit tests for the migration script: feed in sample old-format YAML, check
  the output structure.
- Tests for the consolidator routing: given pending observations of each
  type, check they land in the correct file.
- Tests for the brief service: check it reads ALL sections from both files
  and produces a non-truncated prompt block.
- Tests for the markdown renderer: check the MD is in sync with the YAML.

## Out of scope (separate tracks — do not bundle)

- **Self-model and dreaming.** Specs in `src/orchestrator/self_model/` are
  design only. Implementation is a future track.
- **Weekly summary refactor.** The old weekly summary writer in
  `memory.yaml.weekly_summaries` keeps running; redesign is separate.
- **Multi-message Slack turn observation.** When the user sends multiple
  messages before Sofico replies, currently only the triggering message is
  observed. Fix is separate.

## Open architectural question (NOT for Codex to decide)

The current bootstrap files `SOUL.md`, `IDENTITY.md`, `TEACHING.md` live in
`src/orchestrator/bootstrap/` as Sofi-wide defaults. Today they're loaded as
the base layer of every learner's prompt, with `tutor.yaml.persona`
overriding/supplementing them.

Anna's question: if the goal is that every learner gets a unique tutor
identity and teaching style, why have global defaults at all? Two options:

**Option A — Defaults + per-learner overrides (current pattern, formalized).**
SOUL stays global. IDENTITY and TEACHING become defaults for new users only.
On onboarding, `tutor.yaml.persona` and `tutor.yaml.teaching_style` are written
fresh and from then on are the source of truth — global IDENTITY/TEACHING are
only a fallback for users who haven't onboarded yet.

**Option B — Fully per-learner from a minimal scaffold.**
Drop IDENTITY.md and TEACHING.md as global files. Replace with a single
minimal scaffold (e.g., `BASE_TUTOR.md` — Anna proposed calling it "Sophie")
that's just a few sentences of "be helpful, be clear, be honest" — used only
as a starting prompt for the onboarding LLM that writes the per-learner
`tutor.yaml`. After onboarding, every learner has a fully written
`tutor.yaml` and there is no fallback layer at all. SOUL still stays global
(Sofico's deep core is universal).

Anna leans toward Option B — *"if we can just write new, why override?"* —
and wants this confirmed with colleagues before committing.

**Until this is resolved, Codex should:**

- Implement everything else in this spec.
- Leave `tutor_config_service` reading `SOUL.md`, `IDENTITY.md`, `TEACHING.md`
  as it does today (they continue to feed `voice_block` for users who haven't
  customized).
- Add the new `teaching_style` and `learner_requested_style` fields to
  `tutor.yaml` as additive concatenation — they layer on top of the bootstrap
  files without replacing them.
- Once Anna decides between A and B, a follow-up change either keeps the
  bootstrap files as fallbacks (A) or replaces them with `BASE_TUTOR.md` (B).
