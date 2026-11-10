# Smart Tourism Platform
## Architecture Overview

The detailed design and synchronization decisions are documented in [System Architecture and Cross-Database Integration](system-architecture.md).

### 1. Project Context

The Smart Tourism Platform is a Python-based application that allows users to explore tourist destinations, discover points of interest, manage preferences, publish reviews, and receive personalized recommendations.

The project adopts a polyglot persistence architecture, integrating relational, document-oriented, and vector database systems.

### 2. Project Objectives

- Explore destinations and points of interest.
- Support geographic and natural language searches.
- Manage user profiles, preferences, and favorites.
- Allow users to publish reviews and ratings.
- Provide content-based and personalized recommendations.
- Integrate information from multiple persistence systems.
- Evaluate indexing strategies and query performance.

### 3. Proposed Technologies

| Component | Technology |
|---|---|
| Backend | Python / FastAPI |
| Frontend | Streamlit |
| Relational Database | PostgreSQL |
| Document Database | MongoDB |
| Vector Database | Qdrant |
| Embedding Model | Sentence Transformers |
| Infrastructure | Docker Compose |

### 4. Persistence Strategy

**PostgreSQL:** Stores structured and relational information such as users, destinations, points of interest, preferences, and favorites.

**MongoDB:** Stores reviews and activity events as documents, supporting flexible structures and different interaction types.

**Qdrant:** Stores vector embeddings associated with tourist content, enabling semantic similarity searches and content-based recommendations.

### 5. Integration Strategy

The Python backend coordinates access to all persistence systems. Shared identifiers associate records across databases.

The application will implement at least three cross-database functionalities:

1. Semantic search combining Qdrant and PostgreSQL.
2. Personalized recommendations combining user preferences, activity history, and vector similarity.
3. Point-of-interest details combining PostgreSQL data and MongoDB reviews.

### 6. Architecture Considerations

The design will evaluate:

- Suitability of each persistence paradigm.
- Data modeling patterns and relationships.
- Query execution and indexing.
- Scalability and flexibility.
- Cross-database consistency.
- Data synchronization and update strategies.

The architecture is a preliminary proposal and may be revised following feedback from the professor.