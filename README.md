# CiteMind

CiteMind is an AI agent that checks how AI search engines talk about your website, and suggests how to improve it.

It helps with two things:

- **AEO (Answer Engine Optimisation):** your site gives the direct answer when someone asks a question.
- **GEO (Generative Engine Optimisation):** AI tools name, link to or recommend you in the answers they write.

## How it works

```mermaid
flowchart TD
    A["Add your website"] --> B["Read the site"]
    B --> C["Understand the business"]
    C --> D["Ask AI engines the questions customers ask"]
    D --> E["Score the answers: mentions, citations, competitors"]
    E --> F["Suggest fixes, and you approve each one"]
    F --> G["AEO: be the direct answer"]
    F --> H["GEO: be named and cited"]
    G --> I["Measure again"]
    H --> I
```

## Code

All the code is on the [`develop` branch](https://github.com/AeroScissors/CiteMind/tree/develop).

To try it with Docker:

```bash
git clone -b develop https://github.com/AeroScissors/CiteMind.git
cd CiteMind
docker compose up --build
```

Then open http://localhost:3000. It needs no API keys: without them it uses simulated answers, clearly labelled.

## Status

The site audit works on real websites. Measuring visibility with live AI search engines hasn't been tested yet.

Feedback is welcome: [open an issue](https://github.com/AeroScissors/CiteMind/issues).
