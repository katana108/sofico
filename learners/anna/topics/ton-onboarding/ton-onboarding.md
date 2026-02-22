---
topic: "ton-onboarding"
source: "AlphaTON Onboarding - Tech Concepts Study Guide"
created: 2026-02-22
tags: ["blockchain", "TON", "crypto", "GPU", "RPC", "SDK", "Telegram", "hackathon", "Web3"]
---

# AlphaTON Onboarding - Tech Concepts

Technical Operations Coordinator onboarding guide for understanding TON ecosystem, Shroud RPC platform, and HackATON infrastructure.

## Key Concepts

### Blockchain & Crypto Basics
- **Blockchain**: A shared ledger held by thousands of computers - once written, data cannot be changed. Each block links to the previous via cryptographic hash.
- **Cryptocurrency/Token**: Digital money secured by blockchain. TON is the native currency of The Open Network.
- **Wallet**: Software holding keys to blockchain identity. Address is public (like email), private key is secret (proves ownership). Tonkeeper is a leading TON wallet.
- **Smart Contract**: Self-executing code on blockchain - "IF condition X, THEN action Y" - no middleman needed.

### TON Ecosystem
- **TON (The Open Network)**: High-speed blockchain designed by Telegram. ~900M Telegram users = massive built-in distribution.
- **TON Connect**: Authentication protocol - "Sign in with wallet" instead of username/password.
- **Telegram Mini App (TWA)**: Web app running inside Telegram - no separate download required.

### Shroud Platform
- **RPC (Remote Procedure Call)**: API where you ask a server to run a function - apps query TON blockchain via RPC.
- **Shroud**: AlphaTON's unified RPC infrastructure for TON - handles developer requests, billing, monitoring. Like AWS but for TON blockchain and GPU compute.
- **GPU Compute**: GPUs excel at parallel math operations - ideal for AI/ML inference. Shroud offers GPU workloads via API.
- **SDK**: Software Development Kit - tools/libraries making it easier to build on a platform. Shroud has Go and Python SDKs.
- **MCP Server**: Makes Shroud accessible to AI coding tools (like Claude Code) via Model Context Protocol.
- **WebSocket**: Persistent two-way connection for real-time streaming (vs HTTP's request-response).
- **Prometheus/Grafana**: Monitoring system + dashboard - the engineering "control room".
- **Block Explorer**: Search engine for blockchain transactions.

### HackATON & Dev Rel
- **Hackathon**: Time-limited event where developers build projects for prizes.
- **HackATON**: Platform for running hackathons - registration, submission, judging, payout.
- **Dev Rel**: Developer Relations - community building, documentation, technical advocacy.
- **On-chain**: Data stored on blockchain - immutable, public. Off-chain: regular database - fast, flexible.
- **Genesis Hackathon**: First live event, March 2026 at SXSW.

### Operational Context
- **SXSW**: Hard deadline March 10, 2026 - both Shroud and HackATON must be production-ready.
- **Timezones**: Aleksej (UTC+3 Moscow), Andrey (UTC+9 Japan), Ivan/Anna/Elena (UTC+0/+1 Lisbon).
- **Escalation Flow**: Engineer → Tech Ops → Director.
- **GitHub Issues**: Task tracking next to code - primary engineering tracking tool.

---

## Anki Questions

### Recall

**Q1:** What is a blockchain and why can't data on it be changed?
**A1:** A shared ledger held by many computers simultaneously. Each block links to the previous with a cryptographic hash - change one block and all subsequent hashes break, making tampering detectable.

**Q2:** What is TON and why does its connection to Telegram matter?
**A2:** The Open Network - a high-speed blockchain originally designed by Telegram. The Telegram connection matters because ~900M users = built-in distribution for any TON-based product.

**Q3:** What is RPC and what role does Shroud play?
**A3:** RPC (Remote Procedure Call) lets apps query a blockchain without running a node themselves. Shroud is AlphaTON's RPC infrastructure - it routes, scales, and bills those queries for TON developers.

**Q4:** What is the difference between an SDK and an API?
**A4:** An API is the interface (the menu). An SDK is the toolkit (the recipe book + cooking equipment) that makes it easier to use the API. Andrey is building SDKs so developers don't have to write RPC calls from scratch.

### Explain

**Q5:** What is a Telegram Mini App (TWA) and why is HackATON built as one?
**A5:** A web app running inside Telegram - no separate download required. HackATON uses this because the TON developer community already lives in Telegram, reducing friction to join a hackathon.

**Q6:** What is TON Connect and what problem does it solve?
**A6:** Authentication protocol for TON - lets users sign in to apps by proving wallet ownership. Solves the problem of needing usernames/passwords, replacing them with cryptographic wallet signatures.

**Q7:** What does 'on-chain' mean for HackATON's submission engine?
**A7:** Submissions and payouts are stored and executed on the TON blockchain - making them tamper-proof, publicly verifiable, and automatically enforceable via smart contract, without needing a trusted middleman.

**Q8:** What is Dev Rel and what are Ivan's three main Dev Rel deliverables?
**A8:** Developer Relations - community building and technical advocacy for a platform. Ivan's deliverables: developer journey documented, Shroud RPC bounties designed, onboarding docs drafted.

### Apply

**Q9:** Why is Andrey's timezone the most operationally complex to manage?
**A9:** Andrey is in Japan (UTC+9) - 8-9 hours ahead of Lisbon. By the time Anna/Elena start their day, Andrey's working day is nearly over. Async standups (written updates) are required so he isn't blocked waiting for real-time responses.

**Q10:** What is the hard deadline for both projects and why does it matter?
**A10:** March 10, 2026 - SXSW (South by Southwest) in Austin, Texas. Both Shroud and HackATON must be production-ready for public launch. All sprint plans trace back to this date.

**Q11:** What is a GPU and why does it appear in Shroud's description?
**A11:** A Graphics Processing Unit - originally for game rendering, now used for parallel computation (AI/ML, cryptography). Shroud offers GPU compute via RPC, meaning developers can run GPU workloads via API without owning hardware.

**Q12:** What is the MCP Server milestone in Shroud and why does it matter?
**A12:** MCP (Model Context Protocol) Server makes Shroud's RPC accessible to AI coding tools like Claude. It positions Shroud as AI-native infrastructure - developers using AI assistants can query TON directly through Shroud.

### Connect

**Q13:** What is the escalation flow you manage as Tech Ops?
**A13:** Engineer → Tech Ops → Director. Tech Ops flags issues to the engineer first, gives an agreed resolution window, then escalates to Director if unresolved. You own the decision of when to escalate.

**Q14:** What does Prometheus/Grafana do and why is it a Shroud milestone?
**A14:** Prometheus collects system metrics (requests, errors, latency). Grafana visualises them in dashboards. Together they give engineers real-time visibility into system health - required before a production launch.

**Q15:** What is the relationship between Ivan's work and Aleksej/Andrey's work, and why does this create cross-project dependencies?
**A15:** Ivan's HackATON participants use Shroud's RPC - so Ivan needs API docs, SDK examples, and specific RPC features from Aleksej/Andrey to enable developers at the hackathon. If Shroud deliverables slip, Ivan's Dev Rel work is blocked.
