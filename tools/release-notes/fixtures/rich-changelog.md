# Fixture changelog

## v0.6.4
Update details can show formatted text and pictures.

- **Illustrated notes.** Try **bold**, *italic*, ***both*** and `code<&*>`.
  The literal text A & B < C * D survives unchanged.

  ### On the offer page

  Read the [Update guide](docs/apps/update.md) or [the project](https://handtop.org/).

  - The opening paragraph stays visible.
    - A nested item with **style**.
  - The details are collapsed at first.

  <details><summary>More about A & B < C</summary>

  The code `x * y` stays inline.

  ### Inside the details

  - First detail
    - Nested detail
  - Second detail

  </details>

- **Known limits.**
  - *Offline*: the signed summary stays available.

- **For builders:** test the renderer, then check [the docs](docs/README.md).
