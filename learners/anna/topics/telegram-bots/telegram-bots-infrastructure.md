---
topic: "telegram_bots_infrastructure"
tags: ["telegram", "bot", "api", "webhook", "polling", "architecture", "backend"]
last_reviewed: null
next_review: null
overall_mastery: 0.0
total_sessions: 0

mastery_scores:
  Q1: 0.0
  Q2: 0.0
  Q3: 0.0
  Q4: 0.0
  Q5: 0.0
  Q6: 0.0
  Q7: 0.0
  Q8: 0.0
  Q9: 0.0
  Q10: 0.0
  Q11: 0.0
  Q12: 0.0
  Q13: 0.0
  Q14: 0.0
  Q15: 0.0
---

# Telegram Bots & Infrastructure

A Telegram bot is an account controlled by code rather than a human. From a user's perspective it looks like a contact. Under the hood, it is a server that receives events from Telegram's infrastructure and sends responses via the Bot API.

Metaphor: Telegram is the restaurant floor, the bot is the waiter, your backend server is the kitchen. The Bot API is the pass-through window between them.

---

## Core Concepts

**Telegram Bot API:** A REST API provided by Telegram. Your server sends HTTP requests to it to read messages and send responses. Every request is authenticated by a **bot token** — a secret string issued by @BotFather when you create a bot.

**Bot token:** A unique credential. Must stay private — anyone with it can control your bot.

**Polling:** Your server repeatedly asks Telegram "any new messages?" Inefficient, but simple for development.

**Webhook:** You register a URL; Telegram calls that URL automatically whenever a message arrives. Real-time, efficient. Required for production.

**Update object:** The JSON payload Telegram sends to your webhook. Contains message text, sender ID, chat ID, and more.

---

## How a Message Flows (Webhook Mode)

```
User sends message
  → Telegram receives it
  → Telegram POSTs JSON to your webhook URL
  → Your server parses the update
  → Your code decides how to respond
  → Your server calls Bot API to send reply
  → Telegram delivers reply to user
```

---

## Speech-to-Text in Bots

**Whisper:** OpenAI's open-source speech-to-text model. Accepts audio files, returns transcripts. Handles multiple languages and accents.

**Speaker diarization:** The process of identifying *who* said *what* in a multi-speaker audio recording. Separate from transcription — it labels each segment with a speaker ID. Tools: Pyannote.audio, AWS Transcribe.

---

## Understanding Check: Anki Questions

**Q1:** What is the Telegram Bot API?

**A1:** A web interface (REST API) provided by Telegram that allows external servers to send and receive messages on behalf of a bot account.

**Q2:** What is a bot token and why must it be kept secret?

**A2:** A unique authentication string issued by @BotFather. It authorizes every API request made by your bot. If exposed, anyone can control your bot.

**Q3:** What is polling in the context of Telegram bots?

**A3:** The bot server repeatedly sends requests to Telegram asking for new messages. Simple to implement but inefficient and not suitable for production.

**Q4:** What is a webhook?

**A4:** A URL registered with Telegram that it calls automatically (HTTP POST) every time a message arrives. Real-time and efficient — the server is notified rather than constantly asking.

**Q5:** What is the difference between polling and webhook modes?

**A5:** Polling = bot asks Telegram repeatedly (pull). Webhook = Telegram notifies the bot instantly (push). Webhooks are more efficient and production-standard.

**Q6:** What must your webhook URL have that a plain HTTP URL does not?

**A6:** It must use HTTPS — Telegram requires a valid SSL certificate. Plain HTTP is not accepted.

**Q7:** What is an Update object in the Telegram Bot API?

**A7:** The JSON payload Telegram sends to your webhook. It contains information about the incoming event: message text, sender user ID, chat ID, and timestamp.

**Q8:** Walk through the steps your server takes when it receives an incoming voice message via webhook.

**A8:** Receive POST with update → extract file_id from message → call Bot API to get file download URL → download audio → process (e.g., transcribe) → send reply via Bot API.

**Q9:** What is Whisper and what problem does it solve in a bot context?

**A9:** OpenAI's open-source speech-to-text model. It converts audio files to text transcripts, enabling bots to process voice messages.

**Q10:** What is speaker diarization?

**A10:** The process of segmenting an audio recording by speaker — identifying who said what. It labels transcript segments with speaker identities (Speaker 1, Speaker 2, etc.).

**Q11:** What command registers a webhook with Telegram? What does it require?

**A11:** A GET or POST request to `https://api.telegram.org/bot<TOKEN>/setWebhook?url=<YOUR_HTTPS_URL>`. Requires your bot token and a publicly accessible HTTPS URL.

**Q12:** What are two common reasons a deployed bot stops responding after a few hours?

**A12:** 1. The hosting server went to sleep (free tiers like Render spin down on inactivity). 2. The webhook URL expired or changed (common with ngrok in development).

**Q13:** How does the Telegram bot command structure relate to a command-line interface (CLI)?

**A13:** Both use structured commands with a leading symbol (`/start` in Telegram, `--flag` in CLI). Both expect defined inputs and return defined outputs. The user is issuing instructions to a program through a text interface.

**Q14:** How does a Telegram bot's architecture reflect the general client-server model?

**A14:** Telegram is the client initiating requests; your server is the backend processing them; the Bot API is the agreed protocol (interface) between them. Same pattern as any web app: browser → server → database.

**Q15:** What is the minimal information your bot needs from an incoming message to send a reply?

**A15:** The `chat_id` — it identifies which chat to reply to. Without it, the Bot API doesn't know where to send the response.
