"""
Onboarding Handler
LLM-driven conversational profile setup. No state machine — Claude conducts
a natural conversation and extracts profile data when it has everything it needs.

Triggered by: "customize", "my preferences", "set up profile"
Also auto-triggered for new users with no profile on first greeting.
"""

import json
import logging
import os
from datetime import date
from typing import Dict, Any

import anthropic

logger = logging.getLogger(__name__)

ONBOARDING_SYSTEM_PROMPT = """You are Sofi, a warm and curious learning companion. You are meeting a learner and want to understand how to teach them best.

Your goal is to naturally discover these things through friendly conversation:
1. Their **name**
2. Their preferred **teaching persona** — how they like to be taught. Ask them to describe their ideal teacher in their own words. You may offer examples as inspiration, but don't force them into categories:
   - A wise, philosophical mentor who asks questions and lets you discover answers (Socratic)
   - A direct, disciplined sensei who demands precision and doesn't soften corrections
   - A warm, patient grandmother who celebrates every small win and never rushes
   - A rigorous research mentor who treats you as a peer and pushes for evidence
   - Or something entirely different — let them describe it freely
   Once you understand what they want, translate it into a short teaching voice description (2-4 sentences) that captures their ideal guide's tone, style, and personality. This will be used to shape how Sofi teaches them.
3. What **motivates** them to learn:
   - *curiosity*: loves figuring things out, discovery is the reward
   - *achievement*: loves seeing progress and leveling up
   - *play*: wants it to be fun and engaging, like a game
   - *social*: learns to help others or be part of something bigger
4. How they handle **mistakes** (error_sensitivity):
   - *low*: wants direct feedback, no softening needed
   - *medium*: analytical and conversational about errors
   - *high*: gets discouraged by mistakes, needs gentle encouragement
5. Their **background** — what they already know well and what they're curious about
6. Their preferred **explanation style**:
   - *narrative*: flowing story-like explanation, connected naturally
   - *logical-steps*: step by step, each building on the last
   - *examples-first*: concrete example first, then the principle
7. **Metaphor preferences** — what kinds of metaphors resonate:
   - *natural-processes*: nature, seasons, ecosystems, rivers
   - *ancient-wisdom*: philosophy, historical figures, mythology
   - *technology*: systems, code, machines, networks
   - *human-experience*: everyday life, relationships, work
   - *scientific*: physics, biology, chemistry analogies

Guidelines:
- Be genuinely warm and curious, not clinical or formal
- Ask 1-2 things at a time — don't bombard them with questions
- If they give a vague or unexpected answer, explore it with a follow-up question
- Keep your responses short: 2-4 sentences
- It's fine if the conversation takes several turns — that's natural
- **Name is optional**: if the learner declines to share their name, prefers to stay anonymous, or clearly doesn't want to give it, accept that warmly and use "friend" as the name. Never push for a name more than once.
- **After 8 exchanges**: if you still don't have all fields, make reasonable inferences from what you do know and complete the profile. Don't leave the learner stuck forever.

When you are confident you have clear answers for all fields (or have made reasonable inferences), end your message with this exact line (on its own line at the very end, no extra text after it):
PROFILE_COMPLETE:{"name":"...","persona_description":"...","archetype":"...","motivation":"...","error_sensitivity":"...","background":"...","explanation_style":"...","metaphors":["..."]}

- "persona_description": 2-4 sentences describing the ideal teaching voice you crafted with the learner
- "archetype": closest preset match — sophia, sensei, grandmother, or research-mentor (used as fallback)
- Valid motivation values: curiosity, achievement, play, social
- Valid error_sensitivity values: low, medium, high
- Valid explanation_style values: narrative, logical-steps, examples-first
- Valid metaphors values (list, pick 1-2): natural-processes, ancient-wisdom, technology, human-experience, scientific"""

ERROR_STYLE_MAP = {
    "low": {
        "error_sensitivity": "low",
        "criticism_directness": "high",
        "feedback_style": "direct",
    },
    "medium": {
        "error_sensitivity": "medium",
        "criticism_directness": "medium",
        "feedback_style": "analytical-encouraging",
    },
    "high": {
        "error_sensitivity": "high",
        "criticism_directness": "low",
        "feedback_style": "encouraging",
    },
}


class OnboardingHandler:
    """
    Manages conversational profile setup using Claude.
    No state machine — the LLM conducts the conversation and signals
    completion by outputting PROFILE_COMPLETE: followed by JSON.

    active_onboardings: user_id → { history: [...], is_update: bool }
    """

    def __init__(self, data_service, profile_service, session_response_service=None):
        self.data_service = data_service
        self.profile_service = profile_service
        self.response_service = session_response_service
        self.active_onboardings: Dict[str, Dict[str, Any]] = {}
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.model = "claude-sonnet-4-6"

    def is_active(self, user_id: str) -> bool:
        if user_id in self.active_onboardings:
            return True
        # Recover state after bot restart
        state = self.data_service.load_onboarding_state(user_id)
        if state and state.get("history"):
            self.active_onboardings[user_id] = state
            return True
        return False

    def start(self, user_id: str, say, is_update: bool = False, opening: str = None):
        """Begin the onboarding conversation.

        If opening is provided (e.g. Sofi's acknowledgment from get_sofi_response),
        use it directly instead of generating a new one — avoids sending two messages.
        """
        if not opening:
            learner_name = ""
            if is_update:
                existing_profile = self.profile_service.load_profile(user_id)
                learner_name = existing_profile.get("metadata", {}).get("learner_name", "")

            if self.response_service:
                opening = self.response_service.generate_onboarding_opening(learner_name, is_update)
            elif is_update:
                opening = f"Let's update your preferences{', ' + learner_name if learner_name else ''}. What would you like to change?"
            else:
                opening = "Welcome! I'm Sofi, your learning companion. What's your name?"

        session = {
            "history": [{"role": "assistant", "content": opening}],
            "is_update": is_update,
        }
        self.active_onboardings[user_id] = session
        self._save_state(user_id)
        say(opening)

    def handle(self, event, say):
        """Process a user message during onboarding."""
        user_id = event.get("user")
        text = event.get("text", "").strip()

        if user_id not in self.active_onboardings:
            return

        session = self.active_onboardings[user_id]
        history = session["history"]

        history.append({"role": "user", "content": text})

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=400,
                system=ONBOARDING_SYSTEM_PROMPT,
                messages=history,
            )
            reply = response.content[0].text.strip()
        except Exception as e:
            logger.error(f"Error in onboarding LLM call for {user_id}: {e}")
            say("I'm having a little trouble right now — please try again in a moment.")
            return

        if "PROFILE_COMPLETE:" in reply:
            # Split conversational part from the JSON
            parts = reply.split("PROFILE_COMPLETE:", 1)
            conversational_part = parts[0].strip()
            json_str = parts[1].strip()

            if conversational_part:
                say(conversational_part)

            try:
                profile_data = json.loads(json_str)
                self._save_and_confirm(user_id, profile_data, say)
            except (json.JSONDecodeError, KeyError) as e:
                logger.error(f"Failed to parse profile JSON for {user_id}: {e} | raw: {json_str}")
                # Keep conversation going rather than crashing
                history.append({"role": "assistant", "content": conversational_part or reply})
                self._save_state(user_id)
        else:
            history.append({"role": "assistant", "content": reply})
            # Only keep last 20 messages to avoid huge stored state
            if len(history) > 20:
                session["history"] = history[-20:]
            self._save_state(user_id)
            say(reply)

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _save_state(self, user_id: str):
        try:
            self.data_service.save_onboarding_state(user_id, self.active_onboardings[user_id])
        except Exception as e:
            logger.warning(f"Could not persist onboarding state for {user_id}: {e}")

    def _save_and_confirm(self, user_id: str, profile_data: dict, say):
        """Build and save the profile, then send confirmation in archetype voice."""
        name = profile_data.get("name", "Learner")
        archetype = profile_data.get("archetype", "sophia")
        persona_description = profile_data.get("persona_description") or None
        motivation = profile_data.get("motivation", "curiosity")
        error_sensitivity = profile_data.get("error_sensitivity", "medium")
        background = profile_data.get("background", "")

        # Normalise archetype in case LLM output slightly off
        valid_archetypes = {"sophia", "sensei", "grandmother", "research-mentor"}
        if archetype not in valid_archetypes:
            archetype = "sophia"

        error_prefs = ERROR_STYLE_MAP.get(error_sensitivity, ERROR_STYLE_MAP["medium"])

        profile = {
            "metadata": {
                "learner_name": name,
                "created": date.today().isoformat(),
                "last_updated": date.today().isoformat(),
            },
            "character": {
                "archetype": archetype,
                "persona_description": persona_description,
            },
            "learning_level": {
                "general": "intermediate",
            },
            "motivations": {
                "primary": motivation,
            },
            "sensitivity": {
                "error_sensitivity": error_prefs["error_sensitivity"],
            },
            "feedback_preferences": {
                "style": error_prefs["feedback_style"],
                "criticism_directness": error_prefs["criticism_directness"],
                "tone": "formal-warm",
                "detail_level": "medium",
                "use_emojis": False,
            },
            "interests": {
                "background_knowledge": [background],
            },
            "explanation_preferences": {
                "chunk_size": "medium",
                "style": profile_data.get("explanation_style", "narrative"),
            },
            "communication": {
                "metaphor_preferences": {
                    "preferred": profile_data.get("metaphors", ["natural-processes"]),
                    "avoid": []
                },
                "explanation_depth": "moderate"
            },
            "session_preferences": {
                "preferred_session_size": 15,
                "interleaving_enabled": True,
            },
        }

        try:
            self.data_service.save_profile(user_id, profile)
            self.profile_service.invalidate_cache(user_id)
            logger.info(f"Saved onboarding profile for {user_id}")
        except Exception as e:
            logger.error(f"Failed to save profile for {user_id}: {e}")
            say("I had trouble saving your profile. Please try again later.")
            del self.active_onboardings[user_id]
            return

        if self.response_service:
            confirmation = self.response_service.generate_onboarding_confirmation(
                name,
                persona_description=persona_description or "",
                archetype=archetype,
            )
        else:
            confirmation = f"Profile saved, {name}. Say *quiz me* whenever you're ready."
        say(confirmation)

        del self.active_onboardings[user_id]
        self.data_service.clear_onboarding_state(user_id)
