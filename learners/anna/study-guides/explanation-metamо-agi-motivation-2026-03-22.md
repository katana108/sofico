# MetaMo: AGI Motivational Framework — Study Notes

---

## Overview

**MetaMo** is a formal mathematical framework for designing stable, adaptable, and safe **motivational systems** in AGI agents. It uses **category theory**, **functional analysis**, and **topology**. Core insight: intelligence without sound motivational dynamics leads to self-destructive or erratic behavior.

---

## Motivational State: X = G × M

| Component | Meaning |
|-----------|---------|
| **G** | Goal intensities — how strongly each goal is pursued |
| **M** | Modulators — contextual signals (valence, arousal, safety margin, ethical vigilance, etc.) |

Together, G and M capture what the agent *wants* and *feels*.

---

## Appraisal vs. Decision

- **Appraisal (Ψ)** — *"How do I feel about this?"* → modeled as a **comonad** (extracts context from state)
- **Decision (D)** — *"What should I do?"* → modeled as a **monad** (wraps computation into chosen action)
- **Full cycle:** `F = D ∘ Ψ` → called a **pseudo-bimonad**

---

## Key Structures

### Lax Distributive Law (λ)
Ensures "feel then choose" vs. "choose then feel" differ only by a **small, controlled amount**:
> `λX : Ψ(D(X)) ⟹ D(Ψ(X))`
Prevents cascading mismatches between emotion and rational choice.

### Motivational Coalgebra
Map `α : X → F(X)` — governs one full **perceive → appraise → decide → act** cycle per timestep.

---

## Five Meta-Motivational Principles *(partial)*

1. **Modular Appraisal-Decision Interface** — swapping order produces only bounded difference; appraisal and decision operate on disjoint state channels

---

> 💡 **Key takeaway:** MetaMo treats motivation as mathematically rigorous architecture, not an afterthought — essential for safe self-modifying AGI.