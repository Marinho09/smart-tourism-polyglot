# Functional Requirements

## Smart Tourism Platform

### 1. Overview

The Smart Tourism Platform enables users to discover tourist destinations and points of interest, perform geographic and semantic searches, manage preferences, and obtain personalized recommendations.

### 2. Functional Requirements

| ID | Requirement | Description |
|---|---|---|
| RF01 | Tourist Information | Browse destinations and view information about points of interest. |
| RF02 | Geographic Search | Find points of interest using geographic criteria, including location and distance. |
| RF03 | User Profiles | Create and manage user profiles. |
| RF04 | Preferences and Favorites | Manage tourism preferences and save favourite destinations. Existing POI favourites feed recommendations. |
| RF05 | Reviews and Ratings | Create, view, update, and delete reviews for destinations and points of interest. |
| RF06 | Activity History | Record and retrieve relevant user interactions. |
| RF07 | Semantic Search | Search for points of interest using natural language and vector similarity. |
| RF08 | Recommendations | Generate recommendations based on preferences, activity history, and content similarity. |
| RF09 | POI Details | Display tourist information enriched with reviews and ratings. |

### 3. Cross-Database Integration

The platform will implement the following integrations:

**Integration 1: Semantic Search**

Qdrant retrieves identifiers of semantically relevant points of interest. PostgreSQL retrieves their full structured information.

**Integration 2: Personalized Recommendations**

PostgreSQL provides user preferences, MongoDB provides interaction history, and Qdrant performs similarity searches to identify relevant tourist content.

**Integration 3: Point-of-Interest Details**

PostgreSQL provides the point-of-interest information, while MongoDB provides associated user reviews and ratings.

### 4. Initial Scope

The initial dataset focuses on tourism in Portugal, including destinations, monuments, museums, parks, and other points of interest.

The application will be developed as a functional proof of concept, prioritizing persistence modeling, integration, and query performance over interface aesthetics.
