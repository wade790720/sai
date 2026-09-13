# Architecture Overview

Canonical flow:

Perception → WorldState → Router → Universe → Decision → Interrupt → Outcome → Learning

Sai Core does not own domain expertise. Universes do.

See interactive Architecture view in `/docs/architecture` and diagram sources under `docs/diagrams/`.

For polished exportable HTML architecture maps, Archify (`https://github.com/tt-a1i/archify`) can render typed IR; Sai's in-app map uses `@xyflow/react`.
