---
title: Austin Rental Insight API
emoji: 🏠
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

Backend for the Austin Rental Insight demo (UT Austin course project). It serves a small JSON API over the
apartment agent; the website itself is hosted separately.

Space secrets: `OPENAI_API_KEY`, `HF_TOKEN` (read access to the data repo).
Space variables: `DATA_REPO` (private dataset with austin_housing.db and index/), `ALLOWED_ORIGINS`
(the website's origin, e.g. https://your-site.vercel.app), optional `OPENAI_BASE_URL`, `AGENT_MODEL`,
`ASK_LIMIT_HOUR` (default 20 per visitor), `ASK_LIMIT_DAY` (default 500).
