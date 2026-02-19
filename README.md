# Sofi - Educational Tutor Familiar

*Tutor — Helps people learn, retain, and grow*

Sofi is an educational AI agent that helps people study any subject using spaced repetition and interleaved learning.

## Features

- **Slack Integration** - Chat with Sofi to study
- **Spaced Repetition** - SM-2 algorithm for optimal review scheduling
- **Interleaving** - Mix questions across topics for better retention
- **GitLab Storage** - Study documents and progress stored in GitLab

## Quick Start

### 1. Set up environment

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure API keys

```bash
cp .env.example .env
# Edit .env with your actual keys
```

### 3. Run Sofi

```bash
python src/main.py
```

## Project Structure

```
sofi/
├── src/
│   ├── main.py                 # Entry point
│   ├── slack_bot.py            # Slack connection
│   ├── handlers/
│   │   ├── study_handler.py    # Quiz sessions
│   │   ├── upload_handler.py   # Process documents
│   │   └── progress_handler.py # Show progress
│   ├── services/
│   │   ├── gitlab_service.py   # Read/write GitLab repos
│   │   ├── sm2_service.py      # Spaced repetition
│   │   └── grading_service.py  # AI grades answers
│   └── config/
│       └── personality.json    # Sofi's personality
├── learners/
│   └── anna/                   # Example learner folder
├── .env.example
├── requirements.txt
└── README.md
```

## Commands

| Command | What it does |
|---------|--------------|
| `quiz me` | Start a study session |
| `process [file]` | Create study doc from uploaded file |
| `show progress` | Display mastery stats |
| `help` | Show available commands |

## Configuration

Edit `.env` for API keys:
- `SLACK_BOT_TOKEN` - Slack bot OAuth token
- `SLACK_APP_TOKEN` - Slack app-level token
- `ANTHROPIC_API_KEY` - Claude API key
- `GITLAB_ACCESS_TOKEN` - GitLab personal access token

## License

MIT
