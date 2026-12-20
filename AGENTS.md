# Project agent instructions

## Reuse existing implementation patterns

Before implementing a new card, page, serializer, endpoint, or UI component, search the repository for the closest existing implementation.

- Reuse existing cards, shared components, layouts, serializers, routes, styles, design tokens, translations, and tests wherever practical.
- Prefer extending or composing an existing component over copying it or introducing a parallel visual pattern.
- Keep new cards visually and structurally consistent with comparable cards already used by another Parlameter instance.
- If a reference card exists in this repository, treat its source code as the default starting point.
- Introduce new bespoke code only when existing abstractions cannot satisfy the requirement; document why reuse was not practical.
