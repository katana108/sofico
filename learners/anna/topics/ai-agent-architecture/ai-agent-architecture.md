---
topic: "ai-agent-architecture"
source: "Will's explanation - February 2026"
created: 2026-02-21
tags: ["ai", "architecture", "agents", "mcp"]
---

# AI Agent Architecture: Core Concepts

Understanding the vocabulary of modern AI systems. These terms mean slightly different things in different stacks (OpenAI Agents SDK, Anthropic + MCP, LangChain, AutoGen, etc.), but here are clean systems-level definitions that work across most architectures.

## Big Picture Analogy

Think of an AI system like a startup company:
- **Agent** = the employee with decision-making authority
- **Skills** = what that employee knows how to do
- **Services** = external companies they can hire
- **Handlers** = internal wiring that processes specific events
- **MCP** = a standardized interface so the agent can talk to external tools

---

## Key Concepts

### 1. Agent

An agent is a system that can **perceive context, make decisions, and take actions toward a goal**.

Formally, an agent:
- Has state (memory)
- Has goals
- Can choose actions
- Can use tools
- Can operate over multiple steps

**Difference from a normal LLM call:**
- LLM call = one-shot prediction
- Agent = iterative decision loop

**Typical architecture:**
```python
while not done:
    observe
    reason
    choose action
    execute action
    update memory
```

If you remove autonomy and looping, it's not really an agent — it's just a function call.

---

### 2. MCP (Model Context Protocol)

MCP = **Model Context Protocol**

A standardized way for models to access tools, data, and external systems.

**Analogy:** USB-C for AI models.

Instead of each tool having custom wiring, MCP defines:
- How tools describe themselves
- How models call them
- How responses are structured

**Without MCP:** Every integration is custom, tool discovery is messy
**With MCP:** Tools are standardized resources, the model can dynamically discover capabilities

MCP is **infrastructure, not intelligence**.

---

### 3. Skills

A skill is a **capability the agent can invoke**.

Skills can be:
- Internal reasoning routines
- Tool usage patterns
- Structured workflows
- Prompt templates
- Code functions

**Examples:**
- "Summarize PDF"
- "Send email"
- "Query database"
- "Generate Neo4j Cypher query"

**Important distinction:**
- **Skill** = what the agent knows how to do
- **Service** = what the agent uses externally

A skill might internally call a service.

---

### 4. Services

A service is an **external system accessible via API**.

**Examples:**
- OpenAI API
- Stripe API
- Notion API
- Neo4j database
- Telegram Bot API
- Claude via API

Services are external dependencies. They:
- Run elsewhere
- Have endpoints
- Usually require authentication
- Don't decide goals

**Services don't reason. They respond.**

---

### 5. Handlers

A handler is a **function that responds to a specific event**.

Very common in:
- Web servers
- Telegram bots
- Event-driven systems

**Examples:**
- `on_message` handler
- `on_payment` handler
- `on_webhook` handler
- `on_tool_call` handler

Handlers are not intelligent by default. They're **routing logic**.

**Analogy:** Like receptionists — "When this happens → send to this function."

---

## How They Relate

The layered stack:

```
User
 ↓
Handler (receives event)
 ↓
Agent (decides what to do)
 ↓
Skill (selected capability)
 ↓
Service (external API call)
 ↓
Response
```

---

## Additional Critical Terms

### Tool
Often interchangeable with skill in some frameworks.
Technically: **Tool = callable external function the agent can invoke.**
A tool might wrap a service.

### Orchestrator
Component that manages multiple agents or workflows.
In multi-agent systems:
- Decides who acts
- Manages turn-taking
- Handles coordination

### Memory
Two types:
- **Short-term memory** = conversation state
- **Long-term memory** = vector DB, knowledge graph, etc.

Examples:
- Neo4j = structured memory
- RAG (Retrieval-Augmented Generation) = memory retrieval strategy

### Planner
Some agent systems separate:
- **Planner** → decides steps
- **Executor** → performs steps

This improves reliability for complex tasks.

### Workflow
Predefined sequence of actions.
- **Workflow** = deterministic
- **Agent** = adaptive

---

## Critical Distinctions Table

| Concept | Has Autonomy? | External? | Makes Decisions? |
|---------|---------------|-----------|------------------|
| Agent | Yes | No | Yes |
| Skill | No | No | No |
| Service | No | Yes | No |
| Handler | No | No | No |
| Tool | No | Usually | No |
| MCP | No | Infra | No |

**Only the agent decides.** Everything else is structure or capability.

---

## Common Confusion Points

1. People call everything an "agent"
2. Tool = skill = function in some libraries
3. MCP sometimes confused with plugin systems
4. Handlers get mistaken for intelligence

Most systems marketed as "agents" are actually: LLM + tools + workflow glue.

**True agents require:**
- Goal persistence
- State tracking
- Iterative reasoning

---

## Summary

| Term | Definition |
|------|------------|
| Agent | Decision-maker with goals |
| Skill | Internal capability |
| Service | External API system |
| Tool | Callable function (often wraps service) |
| Handler | Event listener |
| MCP | Standardized interface for tools |

**Only agents think. Everything else is scaffolding.**

---

## Anki Questions

### Recall

**Q1:** What is an agent in AI architecture?
**A1:** A system that can perceive context, make decisions, and take actions toward a goal. It has state (memory), goals, can choose actions, use tools, and operate over multiple steps.

**Q2:** What does MCP stand for and what is it?
**A2:** Model Context Protocol. A standardized way for models to access tools, data, and external systems — like "USB-C for AI models."

**Q3:** What is a skill in the context of AI agents?
**A3:** A capability the agent can invoke — internal reasoning routines, tool usage patterns, structured workflows, prompt templates, or code functions.

**Q4:** What is a service in AI architecture?
**A4:** An external system accessible via API (e.g., OpenAI API, Neo4j database, Telegram Bot API). Services don't reason — they respond.

### Explain

**Q5:** What is the difference between an LLM call and an agent?
**A5:** An LLM call is a one-shot prediction, while an agent is an iterative decision loop with state, goals, and the ability to take multiple actions over time.

**Q6:** What is the difference between a skill and a service?
**A6:** A skill is what the agent knows how to do (internal capability). A service is what the agent uses externally (API system). A skill might internally call a service.

**Q7:** Why is MCP described as "infrastructure, not intelligence"?
**A7:** MCP standardizes how tools describe themselves and how models call them, but it doesn't make decisions — it's just the plumbing that enables tool access.

**Q8:** What is the difference between a workflow and an agent?
**A8:** A workflow is a predefined, deterministic sequence of actions. An agent is adaptive and can make decisions based on context and goals.

### Apply

**Q9:** Draw the layered stack showing how a user request flows through an AI system.
**A9:** User → Handler (receives event) → Agent (decides what to do) → Skill (selected capability) → Service (external API call) → Response

**Q10:** What three requirements must a system have to be considered a "true agent"?
**A10:** Goal persistence, state tracking, and iterative reasoning.

**Q11:** In a Telegram bot architecture, which component receives the incoming message?
**A11:** The handler (e.g., `on_message` handler). It's routing logic that passes the event to the agent for decision-making.

**Q12:** What is the role of an orchestrator in multi-agent systems?
**A12:** It manages multiple agents or workflows — decides who acts, manages turn-taking, and handles coordination.

### Connect

**Q13:** How does the agent-skill-service relationship mirror a company structure?
**A13:** The agent is like an employee with decision-making authority. Skills are what they know how to do. Services are external companies they can hire to perform work.

**Q14:** Compare short-term and long-term memory in AI systems.
**A14:** Short-term memory is conversation state (current context). Long-term memory uses persistent storage like vector DBs or knowledge graphs (e.g., Neo4j) for retrieval across sessions.

**Q15:** Why are most systems marketed as "agents" not true agents?
**A15:** They're actually LLM + tools + workflow glue. True agents require goal persistence, state tracking, and iterative reasoning — most marketed "agents" lack autonomous decision loops.
