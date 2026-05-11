---
topic: "software-deployment-cicd"
source: "Technical documentation on CI/CD pipelines, deployment strategies, and DevOps practices"
created: 2026-04-03
tags: ["procedure", "concept", "principle", "technique"]
---

# CI/CD Pipelines and Software Deployment

Continuous Integration and Continuous Deployment (CI/CD) represents a foundational DevOps practice that automates the journey of code from a developer's machine to production. At its core, the discipline addresses a timeless challenge: how do we move changes reliably, quickly, and safely?

## Core Philosophy

CI/CD is built on the principle that **small, frequent changes are safer than large, infrequent ones**. By integrating code continuously and deploying in small increments, teams reduce the risk of any single deployment causing catastrophic failure. This mirrors the ancient wisdom of gradual, deliberate progress over sudden, uncontrolled change.

## The CI/CD Pipeline Stages

A typical pipeline moves through several gates, each serving as a quality checkpoint:

1. **Source Control Trigger** — A commit or pull request initiates the pipeline
2. **Build** — Code is compiled or bundled into a deployable artifact
3. **Test** — Automated tests (unit, integration, end-to-end) validate correctness
4. **Artifact Storage** — The verified build is stored for deployment
5. **Deploy to Staging** — The artifact is released to a pre-production environment
6. **Acceptance Testing** — Further validation in a production-like environment
7. **Deploy to Production** — The final promotion to live users

## Key Concepts

- **Continuous Integration (CI):** The practice of merging developer code changes into a shared repository frequently (often multiple times per day), with each merge triggering automated builds and tests
- **Continuous Deployment (CD):** Every change that passes all pipeline stages is automatically deployed to production without manual intervention
- **Continuous Delivery:** Similar to Continuous Deployment, but requires a manual approval step before production release — a deliberate human gate
- **Pipeline:** An automated sequence of stages that code must pass through from commit to production
- **Artifact:** The compiled, packaged output of a build stage (e.g., a Docker image, JAR file, or ZIP archive) that is versioned and stored
- **Build Trigger:** The event that initiates a pipeline run — commonly a code commit, pull request, or scheduled time
- **Environment:** A distinct deployment target (development, staging, production), each with its own configuration and access controls
- **Blue-Green Deployment:** A zero-downtime strategy maintaining two identical production environments; traffic is switched from the active ("blue") to the new ("green") version atomically
- **Canary Release:** A strategy that routes a small percentage of real traffic to the new version before full rollout, reducing blast radius if problems emerge
- **Rollback:** The ability to revert a deployment to a previous known-good version, essential for recovering from failed releases
- **Infrastructure as Code (IaC):** Managing and provisioning infrastructure through machine-readable configuration files rather than manual processes, enabling repeatability and version control
- **Feature Flags:** Runtime toggles that allow code to be deployed but not yet activated for users, decoupling deployment from feature release
- **Idempotency:** The property of a deployment or operation that produces the same result regardless of how many times it is executed — a critical safety property in automated systems

## Deployment Strategies Compared

| Strategy | Risk | Downtime | Rollback Speed |
|---|---|---|---|
| Recreate | High | Yes | Slow |
| Rolling Update | Medium | No | Medium |
| Blue-Green | Low | No | Instant |
| Canary | Very Low | No | Fast |

## Testing in the Pipeline

Tests are layered by scope and cost:
- **Unit tests** — Fast, isolated, run on every commit
- **Integration tests** — Verify interactions between components
- **End-to-end (E2E) tests** — Simulate real user journeys; slowest but most comprehensive
- **Smoke tests** — Quick sanity checks run immediately after deployment to verify basic functionality

The principle here is the **test pyramid**: many unit tests at the base, fewer integration tests in the middle, and a small number of E2E tests at the top.

---

## Anki Questions

### Recall

**Q1:** What is the key difference between Continuous Delivery and Continuous Deployment?
**A1:** Continuous Delivery requires a manual approval step before releasing to production, while Continuous Deployment automatically pushes every passing change to production without human intervention.

**Q2:** What is a deployment artifact in the context of a CI/CD pipeline?
**A2:** An artifact is the compiled, packaged output of a successful build stage — such as a Docker image, JAR file, or ZIP archive — that is versioned and stored for later deployment.

**Q3:** What is a canary release strategy?
**A3:** A canary release routes a small percentage of live production traffic to the new version of an application before rolling it out fully, allowing teams to detect problems early while limiting the number of affected users.

**Q4:** What does "idempotency" mean in the context of deployments?
**A4:** An idempotent deployment or operation produces the same result regardless of how many times it is executed, meaning running it once or ten times leaves the system in the same final state.

### Explain

**Q5:** Why do CI/CD practices favour small, frequent code changes over large, infrequent releases?
**A5:** Small, frequent changes reduce the surface area of any single deployment, making it far easier to identify the source of a problem if one arises. Large releases bundle many changes together, turning debugging into searching for a needle in a haystack and increasing the risk of compounding failures.

**Q6:** Why is the "test pyramid" model — many unit tests, fewer integration tests, even fewer E2E tests — considered good practice?
**A6:** Unit tests are fast and cheap to run, providing rapid feedback on individual components. Integration and E2E tests are slower and more expensive to maintain, so they are used more selectively. The pyramid shape ensures the pipeline runs quickly on every commit while still providing broad coverage at each level.

**Q7:** How does a blue-green deployment achieve zero downtime during a release?
**A7:** Blue-green maintains two identical production environments simultaneously. The current live version runs on "blue" while the new version is deployed and validated on "green." Traffic is then switched to "green" in a single atomic step; if anything fails, traffic is instantly switched back to "blue."

**Q8:** Why is Infrastructure as Code (IaC) considered important for reliable CI/CD pipelines?
**A8:** IaC ensures that environments are created consistently and repeatably from version-controlled configuration files, eliminating the "works on my machine" problem. It also means environment changes are subject to the same review and audit processes as application code, reducing configuration drift between environments.

### Apply

**Q9:** Your team deploys a new feature and immediately notices increased error rates in production. What steps would you take using CI/CD best practices?
**A9:** First, trigger an immediate rollback to the previous known-good artifact to restore service for users. Then investigate the failed deployment in a staging environment to identify the root cause before re-attempting the release.

**Q10:** How would you use feature flags to safely release a risky new feature to users?
**A10:** Deploy the code with the feature flag set to "off" for all users, verifying the deployment itself is stable. Then gradually enable the flag for a small subset of users (e.g., internal testers, then 1%, then 10%), monitoring error rates and performance at each step before enabling it for everyone.

**Q11:** A colleague proposes skipping integration tests on a pipeline to make it faster. How would you evaluate this trade-off?
**A11:** Removing integration tests speeds up the pipeline but eliminates the layer that catches failures at the boundaries between components — bugs that unit tests cannot detect. A better approach would be to optimise or parallelise the integration tests rather than remove them, or run them on a separate scheduled pipeline rather than on every single commit.

**Q12:** You are setting up a pipeline for a service that must never have downtime. Which deployment strategy would you recommend and why?
**A12:** Blue-green deployment or canary releases are both appropriate. Blue-green provides an instant atomic cutover with immediate rollback capability. Canary is preferable if you also want to validate the new version under real traffic before full exposure, as it further reduces risk at the cost of slightly more complex traffic management.

### Connect

**Q13:** How does the concept of a "build trigger" relate to the broader goal of Continuous Integration?
**A13:** The build trigger is the mechanism that operationalises CI's core principle: every code change should be automatically validated. By firing a pipeline on every commit or pull request, the trigger ensures integration problems are surfaced within minutes rather than accumulating undetected, directly realising the promise of continuous, rapid feedback.

**Q14:** How do rollback capabilities and canary releases work together as complementary risk management strategies?
**A14:** Canary releases are a proactive strategy — they limit blast radius by exposing only a fraction of users to a new version before it is fully rolled out. Rollback is a reactive strategy — it restores a previous state once a problem has already been detected. Together, they form a defence-in-depth approach: canary reduces the probability of a widespread incident, while rollback ensures recovery is fast if one occurs regardless.

**Q15:** What is the relationship between Infrastructure as Code and the reproducibility of pipeline environments?
**A15:** IaC makes environments reproducible by encoding their configuration as version-controlled files, meaning any environment — staging, production, disaster recovery — can be rebuilt identically on demand. This directly supports CI/CD reliability because a pipeline is only trustworthy if the environment it tests against closely and consistently mirrors the environment where code will ultimately run.