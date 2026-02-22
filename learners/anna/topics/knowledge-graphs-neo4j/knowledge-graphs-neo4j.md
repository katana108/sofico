---
topic: "knowledge_graphs_neo4j"
tags: ["knowledge_graph", "neo4j", "cypher", "graph_database", "RAG", "nodes", "edges", "spaced_repetition"]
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

# Knowledge Graphs & Neo4j

A knowledge graph is a network where **entities are nodes** and **relationships between them are edges**. Unlike a table (rigid rows and columns), a graph represents any messy, interconnected reality — closer to how ideas actually relate in a mind.

Neo4j is the most widely used graph database. **Cypher** is its query language, designed to look like the patterns you're trying to find — using ASCII art to represent nodes and relationships.

Metaphor: a relational database is a filing cabinet with labeled drawers. A graph database is a spider's web — everything connected, and you navigate by following threads.

---

## Core Concepts

**Node:** An entity — a concept, person, document, event, skill. Represented as a circle. In Cypher: `(NodeName:Label {property: value})`

**Edge (relationship):** A named, directional connection between two nodes. In Cypher: `[:RELATIONSHIP_TYPE]` with an arrow showing direction: `-[:RELATES_TO]->`

**Label:** A category tag on a node. A node can have multiple labels. Example: `(:Concept)`, `(:Person)`, `(:Source)`

**Property:** A key-value attribute on a node or edge. Example: `{name: "Active Inference", difficulty: 3}`

**Graph schema:** The blueprint — what node types exist, what relationships are allowed, what properties they carry. Like a map before the territory is populated.

**Graph instance:** The actual data — specific nodes and relationships in the database.

---

## Cypher Basics

Create a node:
```cypher
CREATE (:Concept {name: "Active Inference"})
```

Create a relationship:
```cypher
MATCH (a:Concept {name: "Active Inference"}), (b:Concept {name: "Free Energy"})
CREATE (a)-[:REQUIRES]->(b)
```

Find all nodes connected to a given node:
```cypher
MATCH (n {name: "MAGUS"})-[r]-(connected)
RETURN n, r, connected
```

---

## RAG (Retrieval-Augmented Generation)

RAG is an architecture where a language model retrieves relevant context from an external source before generating a response, rather than relying solely on training memory.

Metaphor: a scholar with no personal library. Before answering, they run to the library, retrieve the relevant pages, read them, then respond based on what they just found. Without RAG: answers from memory alone — fast but possibly outdated or wrong.

In a graph-based RAG system: the LLM generates a Cypher query from a user's natural language question → Neo4j retrieves relevant nodes and relationships → the LLM uses that context to answer.

---

## Understanding Check: Anki Questions

**Q1:** What is a node in a knowledge graph?

**A1:** An entity or concept — any "thing" being represented. Displayed as a circle in graph visualizations. Examples: a person, a concept, a document, a skill.

**Q2:** What is an edge (relationship) in a knowledge graph?

**A2:** A named, directional connection between two nodes. It describes how the nodes relate. Example: `(Anna)-[:DEVELOPED]->(MAGUS)`.

**Q3:** What is Cypher?

**A3:** Neo4j's query language. It uses ASCII-art syntax — parentheses for nodes, brackets for relationships, arrows for direction — designed to look like the graph structure you're querying.

**Q4:** Write a Cypher command to create a node labeled `Concept` with the name "Cognitive Debt".

**A4:** `CREATE (:Concept {name: "Cognitive Debt"})`

**Q5:** Why is a graph database better than a relational (table) database for representing interconnected knowledge?

**A5:** Relational databases require expensive JOIN operations to traverse connections. Graph databases store relationships as first-class objects — traversal is fast and natural. Knowledge is inherently networked, not tabular.

**Q6:** What is the difference between a graph schema and a graph instance?

**A6:** Schema = the blueprint defining node types, relationship types, and properties. Instance = the actual data populated in the database. Schema is the map; instance is the territory.

**Q7:** What is RAG (Retrieval-Augmented Generation)?

**A7:** An architecture where an LLM retrieves relevant context from an external source (database, graph, document store) before generating its response, rather than relying only on training memory.

**Q8:** How does graph-based RAG work step by step?

**A8:** 1. User asks a question in natural language. 2. LLM converts it to a Cypher query. 3. Neo4j retrieves relevant nodes and relationships. 4. LLM uses the retrieved context to generate an informed answer.

**Q9:** What Cypher query finds all nodes directly connected to a node named "MAGUS"?

**A9:** `MATCH (n {name: "MAGUS"})-[r]-(connected) RETURN n, r, connected`

**Q10:** What properties would you add to concept nodes to support spaced repetition scheduling?

**A10:** `last_reviewed` (date), `next_review` (date), `ease_factor` (float, default 2.5), `interval_days` (int), `repetitions` (int). These are the SM-2 algorithm fields.

**Q11:** What is a label in Neo4j?

**A11:** A category tag on a node used to group similar nodes. A node can have multiple labels. Examples: `:Concept`, `:Person`, `:Source`. Labels are used to filter nodes in queries.

**Q12:** How does a knowledge graph relate to how associative human memory works?

**A12:** The hippocampus encodes memories as associative networks — activating one memory activates connected ones. A knowledge graph mirrors this: you navigate by following relationships, not by looking up addresses.

**Q13:** How does graph traversal support curriculum design in a learning system?

**A13:** Concept nodes are connected by prerequisite and related-to edges. A tutor AI traverses the graph from the current concept to adjacent ones at the right difficulty — the graph structure encodes the pedagogical path.

**Q14:** Compare Neo4j to Obsidian's linked notes — what do they share and how do they differ?

**A14:** Both represent nodes (notes/concepts) connected by links (edges). Both allow navigation by following connections. Differences: Obsidian is human-readable, unstructured, and not queryable programmatically. Neo4j enforces schema, stores typed properties, and is queryable at scale by machines.

**Q15:** What is the LangChain component used to connect a Neo4j graph to an LLM?

**A15:** `Neo4jGraph` (connector for authentication and querying) and `GraphCypherQAChain` (lets the LLM auto-generate Cypher from natural language questions and return answers based on graph results).
