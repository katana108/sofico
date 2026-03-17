"""
Onboarding Handler
Runs a 5-question conversational setup to build a learner's profile.yaml

Triggered by: "customize", "my preferences", "set up profile"
Also auto-triggered for new users with no profile on first greeting.

State machine:
    name → archetype → motivation → error_style → background → done
"""

import logging
from datetime import date
from typing import Dict, Any

logger = logging.getLogger(__name__)

# ── Archetype options ────────────────────────────────────────────────────────

ARCHETYPES = {
    "1": ("sophia",          "Wise mentor — thoughtful, philosophical, Socratic"),
    "2": ("sensei",          "Martial arts master — direct, disciplined, demands precision"),
    "3": ("grandmother",     "Patient teacher — gentle, encouraging, thorough"),
    "4": ("research-mentor", "Research advisor — rigorous, empirical, treats you as a peer"),
}

# ── Motivation options ───────────────────────────────────────────────────────
# Based on four intrinsic motivation types from educational research.
# Each type produces genuinely different Sofi behavior:
#   curiosity   → highlights surprising patterns, "what's fascinating here is..."
#   achievement → progress framing, milestones, "you've improved X% on this"
#   play        → lighter tone, variety, gamified language
#   social      → contribution framing, "imagine explaining this to a colleague..."

MOTIVATIONS = {
    "1": "curiosity",
    "2": "achievement",
    "3": "play",
    "4": "social",
}

# ── Error sensitivity options ────────────────────────────────────────────────

ERROR_STYLES = {
    "1": {
        "error_sensitivity": "low",
        "criticism_directness": "high",
        "feedback_style": "direct",
    },
    "2": {
        "error_sensitivity": "medium",
        "criticism_directness": "medium",
        "feedback_style": "analytical-encouraging",
    },
    "3": {
        "error_sensitivity": "high",
        "criticism_directness": "low",
        "feedback_style": "encouraging",
    },
}

# ── Archetype confirmation messages ─────────────────────────────────────────

CONFIRMATIONS = {
    "sophia": (
        "Wonderful, {name}. I will be your guide through the landscapes of knowledge. "
        "Your profile is saved — say *quiz me* whenever you're ready."
    ),
    "sensei": (
        "Very well, {name}. Train with intention. There is no wasted effort here. "
        "Profile saved — say *quiz me* when you are ready."
    ),
    "grandmother": (
        "How lovely to meet you, {name}. I'll be right here with you, every step of the way. "
        "Your profile is ready — just say *quiz me* to begin."
    ),
    "research-mentor": (
        "Excellent, {name}. We'll approach this empirically — evidence, precision, rigor. "
        "Profile saved — say *quiz me* to begin."
    ),
}


class OnboardingHandler:
    """
    Manages the conversational profile setup for new and returning learners.

    active_onboardings: user_id → { state, draft }
    """

    STATES = ["name", "archetype", "motivation", "error_style", "background"]

    def __init__(self, data_service, profile_service):
        self.data_service = data_service
        self.profile_service = profile_service
        self.active_onboardings: Dict[str, Dict[str, Any]] = {}

    def is_active(self, user_id: str) -> bool:
        if user_id in self.active_onboardings:
            return True
        # Check disk — recovers state after bot restart
        state = self.data_service.load_onboarding_state(user_id)
        if state:
            self.active_onboardings[user_id] = state
            return True
        return False

    def start(self, user_id: str, say, is_update: bool = False):
        """Begin the onboarding flow."""
        if is_update:
            # Skip name on updates — load existing name from profile
            existing_profile = self.profile_service.load_profile(user_id)
            existing_name = existing_profile.get("metadata", {}).get("learner_name", "")
            session = {"state": "archetype", "draft": {"name": existing_name}, "is_update": True}
            self.active_onboardings[user_id] = session
            self._save_state(user_id)
            say(
                "Let's update your preferences. I'll ask you a few quick questions.\n\n"
                "How would you like me to show up for you?\n\n"
                "*1* — Wise mentor — thoughtful, philosophical, asks you to reflect\n"
                "*2* — Martial arts master — direct, disciplined, demands precision\n"
                "*3* — Patient teacher — gentle, encouraging, thorough\n"
                "*4* — Research advisor — rigorous, curious, precise\n\n"
                "Type *1, 2, 3, or 4*."
            )
        else:
            session = {"state": "name", "draft": {}, "is_update": False}
            self.active_onboardings[user_id] = session
            self._save_state(user_id)
            say(
                "Welcome! I'm *Sofi*, your learning companion. "
                "Before we begin, I'd love to get to know you a little.\n\n"
                "What's your name?"
            )

    def handle(self, event, say):
        """Process the user's current answer and advance the state machine."""
        user_id = event.get("user")
        text = event.get("text", "").strip()

        if user_id not in self.active_onboardings:
            return

        session = self.active_onboardings[user_id]
        state = session["state"]

        if state == "name":
            self._handle_name(user_id, text, say)

        elif state == "archetype":
            self._handle_archetype(user_id, text, say)

        elif state == "motivation":
            self._handle_motivation(user_id, text, say)

        elif state == "error_style":
            self._handle_error_style(user_id, text, say)

        elif state == "background":
            self._handle_background(user_id, text, say)

    # ── State handlers ────────────────────────────────────────────────────────

    def _save_state(self, user_id: str):
        try:
            self.data_service.save_onboarding_state(user_id, self.active_onboardings[user_id])
        except Exception as e:
            logger.warning(f"Could not persist onboarding state for {user_id}: {e}")

    def _handle_name(self, user_id: str, text: str, say):
        parts = text.strip().split()
        if not parts:
            say("What's your name? (just type it and hit send)")
            return
        name = parts[0].capitalize()  # Just the first word
        self.active_onboardings[user_id]["draft"]["name"] = name
        self.active_onboardings[user_id]["state"] = "archetype"
        self._save_state(user_id)

        say(
            f"Nice to meet you, *{name}*! How would you like me to show up for you?\n\n"
            "*1* — Wise mentor — thoughtful, philosophical, asks you to reflect\n"
            "*2* — Martial arts master — direct, disciplined, demands precision\n"
            "*3* — Patient teacher — gentle, encouraging, thorough\n"
            "*4* — Research advisor — rigorous, curious, precise\n\n"
            "Type *1, 2, 3, or 4*."
        )

    def _handle_archetype(self, user_id: str, text: str, say):
        choice = text.strip()
        if choice not in ARCHETYPES:
            say("Just type *1, 2, 3, or 4* to choose.")
            return

        archetype, _ = ARCHETYPES[choice]
        self.active_onboardings[user_id]["draft"]["archetype"] = archetype
        self.active_onboardings[user_id]["state"] = "motivation"
        self._save_state(user_id)

        say(
            "What makes learning enjoyable for you?\n\n"
            "*1* — Curiosity — I love figuring things out and asking 'why' — the discovery is the reward\n"
            "*2* — Achievement — I love seeing progress and leveling up — finishing things motivates me\n"
            "*3* — Play — I want it to be fun and engaging — if it feels like a game, I'm in\n"
            "*4* — Social — I learn to help others or be part of something bigger\n\n"
            "Type *1, 2, 3, or 4*."
        )

    def _handle_motivation(self, user_id: str, text: str, say):
        choice = text.strip()
        if choice not in MOTIVATIONS:
            say("Just type *1, 2, 3, or 4* to choose.")
            return

        motivation = MOTIVATIONS[choice]
        self.active_onboardings[user_id]["draft"]["motivation"] = motivation
        self.active_onboardings[user_id]["state"] = "error_style"
        self._save_state(user_id)

        say(
            "When you get something wrong, what works best?\n\n"
            "*1* — Just tell me directly — I don't need softening\n"
            "*2* — Show me where I went wrong, conversationally\n"
            "*3* — Be gentle — mistakes discourage me\n\n"
            "Type *1, 2, or 3*."
        )

    def _handle_error_style(self, user_id: str, text: str, say):
        choice = text.strip()
        if choice not in ERROR_STYLES:
            say("Just type *1, 2, or 3* to choose.")
            return

        error_prefs = ERROR_STYLES[choice]
        self.active_onboardings[user_id]["draft"]["error_prefs"] = error_prefs
        self.active_onboardings[user_id]["state"] = "background"
        self._save_state(user_id)

        say(
            "Last one. Tell me a bit about yourself:\n\n"
            "• What do you already know well?\n"
            "• What are you curious about beyond what you're currently studying?\n\n"
            "A few sentences is plenty — this helps me find good analogies when I explain things."
        )

    def _handle_background(self, user_id: str, text: str, say):
        self.active_onboardings[user_id]["draft"]["background"] = text
        self._save_and_confirm(user_id, say)

    # ── Profile save ──────────────────────────────────────────────────────────

    def _save_and_confirm(self, user_id: str, say):
        """Build the profile dict, save it, and send confirmation."""
        draft = self.active_onboardings[user_id]["draft"]
        name = draft.get("name", "Learner")
        archetype = draft.get("archetype", "sophia")
        motivation = draft.get("motivation", "curiosity")
        error_prefs = draft.get("error_prefs", ERROR_STYLES["2"])
        background = draft.get("background", "")

        profile = {
            "metadata": {
                "learner_name": name,
                "created": date.today().isoformat(),
                "last_updated": date.today().isoformat(),
            },
            "character": {
                "archetype": archetype,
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

        # Send confirmation in the learner's chosen archetype voice
        template = CONFIRMATIONS.get(archetype, CONFIRMATIONS["sophia"])
        say(template.format(name=name))

        del self.active_onboardings[user_id]
        self.data_service.clear_onboarding_state(user_id)
