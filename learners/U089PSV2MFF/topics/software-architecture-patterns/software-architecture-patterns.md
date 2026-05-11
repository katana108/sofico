---
topic: "software-architecture-patterns"
source: "Technical architecture diagram and system design documentation (PNG)"
created: 2026-04-03
tags: ["concept", "principle", "relationship", "pattern"]
---

# Software Architecture & System Design Patterns

## Overview

This document covers core principles of software system architecture, including layered design, component relationships, data flow, and the interplay between front-end and back-end concerns. These patterns are foundational for understanding how modern software systems are structured and how components communicate.

## Key Concepts

- **Layered Architecture:** Systems are divided into distinct layers (e.g., presentation, business logic, data), where each layer has a specific responsibility and communicates only with adjacent layers. This separation of concerns improves maintainability and testability.

- **Component Coupling:** The degree to which components depend on one another. Loose coupling is preferred because it allows components to be changed independently without cascading failures.

- **Abstraction:** Hiding implementation details behind a well-defined interface. Consumers of a component need only understand *what* it does, not *how* it does it.

- **Data Flow:** The path data takes as it moves through a system — from input, through processing layers, to output or storage. Understanding data flow helps identify bottlenecks and points of failure.

- **Interface / Contract:** A formal agreement between components about how they will communicate — what inputs are accepted and what outputs are produced. Contracts enable parallel development and substitution of implementations.

- **Encapsulation:** Bundling data and the operations that act on it within a single unit (e.g., a class or module), restricting direct access from outside. This protects internal state and enforces consistent usage.

- **Cohesion:** How closely related and focused the responsibilities of a single component are. High cohesion means a module does one thing well; low cohesion means it handles unrelated tasks.

- **Separation of Concerns (SoC):** A design principle where a program is divided into distinct sections, each addressing a separate concern. This reduces complexity and makes reasoning about any one section easier.

- **Dependency Injection:** A technique where a component receives its dependencies from outside rather than creating them itself. This makes components more testable and flexible.

- **Single Responsibility Principle (SRP):** Every module or class should have one, and only one, reason to change. Closely related to high cohesion.

- **System Boundaries:** The defined edges of a system — what is inside versus outside. Clear boundaries make integration, security, and testing more manageable.

- **Scalability:** The ability of a system to handle increased load by adding resources. Architectural decisions made early significantly affect how easily a system can scale.

---

## Anki Questions

### Recall

**Q1:** What is the Single Responsibility Principle (SRP)?
**A1:** SRP states that every module or class should have one, and only one, reason to change. This means each unit of code should address exactly one concern or responsibility.

**Q2:** What does "loose coupling" mean in software architecture?
**A2:** Loose coupling means that components depend on each other as little as possible. Changes to one component have minimal or no impact on others, making the system easier to maintain and evolve.

**Q3:** What is dependency injection?
**A3:** Dependency injection is a technique where a component receives the objects it depends on from an external source rather than creating them internally. This makes components more modular, testable, and flexible.

**Q4:** Define "cohesion" as used in software design.
**A4:** Cohesion refers to how closely related the responsibilities within a single component are. High cohesion means the component does one focused thing well; low cohesion means it handles multiple unrelated tasks.

---

### Explain

**Q5:** Why is separation of concerns considered a foundational design principle?
**A5:** Separation of concerns reduces complexity by ensuring each part of a system handles only one aspect of the problem. This makes individual sections easier to understand, test, and modify without unintended side effects on other parts.

**Q6:** How does abstraction enable teams to work in parallel on a software project?
**A6:** Abstraction defines clear interfaces — contracts about inputs and outputs — so one team can develop the internals of a component while another team builds against its interface. Neither team needs to know the other's implementation details.

**Q7:** Why does architectural coupling matter for system scalability?
**A7:** Tightly coupled systems require multiple components to change or scale together, which is costly and error-prone. Loosely coupled architectures allow individual components to be scaled independently based on where demand is highest.

**Q8:** What problem does encapsulation solve, and why is it important in larger systems?
**A8:** Encapsulation prevents external code from directly manipulating a component's internal state, which could leave it in an inconsistent or invalid condition. In larger systems, this boundary enforcement is critical for predictability and reducing bugs.

---

### Apply

**Q9:** You are designing a module that handles both user authentication and email formatting. How would you improve this design using SRP?
**A9:** Split the module into two separate components — one responsible solely for authentication logic and one responsible solely for email formatting. Each can then be developed, tested, and changed independently.

**Q10:** A team notices that changing the database schema always requires changes in the UI layer. Which architectural principle is being violated, and how would you address it?
**A10:** This violates separation of concerns and indicates tight coupling between layers. Introducing an abstraction layer (such as a repository or data access layer) would insulate the UI from database implementation details.

**Q11:** How would you apply dependency injection to make a class that sends notifications easier to test?
**A11:** Instead of having the notification class instantiate its email or SMS service internally, inject the service as a parameter at construction time. In tests, you can then pass in a mock service that records calls without sending real messages.

**Q12:** A component in your system is growing and now handles data validation, business logic, and database writes. What refactoring approach would you take, and why?
**A12:** Decompose the component into three focused modules — one for validation, one for business logic, and one for persistence. This raises cohesion in each module and makes each easier to test, reuse, and modify without affecting the others.

---

### Connect

**Q13:** How do cohesion and coupling relate to each other, and why are both important to consider together?
**A13:** High cohesion and loose coupling are complementary goals: high cohesion keeps a component focused on one thing, while loose coupling minimizes its dependencies on other components. Together they produce a system where components are easy to understand in isolation and can change without rippling effects throughout the codebase.

**Q14:** How does the concept of system boundaries connect to security concerns in software architecture?
**A14:** System boundaries define what is inside versus outside a system, which directly maps to trust boundaries in security. Code crossing a system boundary — such as user input entering an application — must be validated and treated as untrusted, making boundary clarity essential for preventing vulnerabilities like injection attacks.

**Q15:** How does layered architecture relate to the principle of abstraction, and what trade-off does it introduce?
**A15:** Layered architecture enforces abstraction by requiring each layer to expose only a defined interface to the layer above, hiding its implementation. The trade-off is that strict layering can introduce performance overhead and added complexity for simple operations that must pass through multiple layers unnecessarily.