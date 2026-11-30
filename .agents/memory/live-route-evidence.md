---
name: Live route evidence
description: How to reconcile source route lists, health directories, and actual API operation results.
---

Treat source route maps, the global `/health` directory, module-specific health routes, and direct GET/POST results as separate evidence. A source route may not be deployed; global health may omit a working module route or advertise an operation that returns 404. A timeout, 401, 403, or 5xx is not proof that a route does not exist.

**Why:** A live catalog audit found source routes that consistently returned 404, health-listed routes that returned 404 directly, and module routes that worked despite being absent from global health.

**How to apply:** Use valid method-specific inputs and returned task/resource IDs. Remove a route only when it is absent from the authoritative public contract and live checks confirm it is unavailable; treat contradictory evidence as a backend inconsistency to report rather than silently resolving it.
