# TODO — out of scope for the hackathon sprint

Explicitly excluded by the sprint brief (not started):

- Authentication / multi-user, sharing sessions between users, inter-user comments
- Versioning / history of proposals (only the latest proposal per zone is stored)
- Bulk ZIP export
- Keyboard shortcuts
- Mobile responsive layout (desktop-first)
- Front-end framework or build system

Found during the sprint, deferred:

- **Drawing zones in the new viewer.** The API still supports user-drawn markers (`POST …/markers` with
  selection offsets, table cells, PDF bboxes) but the new UI only displays them; untagged templates rely on
  `<here>` tags or the deterministic fallback detection.
- **Remove documents** from a session (no DELETE route for context / target files yet).
- **Smarter confidence**: BM25 is lexical (no stemming, "hosted" ≠ "hosting"); an embedding-based or
  answer-grounding check would separate "no evidence" from "different wording".
- **Numeric consistency checks** for forms like purchase orders (line total = quantity × unit price).
- **Animated demo GIF** for the README (screenshots are real runs; recording a 2–3 min CPU generation as a
  GIF was not worth the size).
- Legacy top-level `context/`, `tocomplete/`, `output/` folders and their `DOCUWRITER_*_DIR` settings are no
  longer used by the web app; remove them with the CLI-era code paths.
- `fitz` import is deprecated by PyMuPDF in favour of `import pymupdf`.
