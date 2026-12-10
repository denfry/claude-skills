---
name: docx-preflight
description: Use before a Word document (.docx) is sent, submitted, published or attached - a report, thesis, contract, specification or letter - or when asked to check a docx for hidden content, tracked changes, comments, metadata, broken references, placeholders, homoglyphs or ГОСТ 7.32 formatting. Runs a read-only checker and explains each finding and how to fix it in Word.
---

# Preflight a .docx

1. **Run the checker.** It reads the file and never changes it:

   ```bash
   python "${CLAUDE_PLUGIN_ROOT}/scripts/preflight.py" <file.docx> [more.docx] [--profile gost-7.32] [--json]
   ```

   Use `--profile gost-7.32` for Russian reports, theses (ВКР, курсовые) and research
   reports (НИР), or when the user mentions ГОСТ, margins or formatting rules. When an
   institution's own rules differ from ГОСТ 7.32 (14 pt vs 12 pt, other margins), their
   rules win, so say which findings stop applying.

2. **Read the findings by level.**
   - **ERROR** is something the reader will see or the file will betray: tracked changes,
     comments, hidden, white or 1-pt text, broken cross-references, macros. Fix every
     one before sending.
   - **WARN** is likely wrong: names in the properties, a generator trace, homoglyph
     words, invisible characters, placeholders, stale fields, ГОСТ deviations.
   - **INFO** is worth a glance only.

3. **Fix in Word, or with the user's consent in the file.** The usual fixes:

   | Finding | Fix |
   |---|---|
   | tracked-changes | Review → Accept → Accept All Changes (or Reject), then turn Track Changes off |
   | comments | Review → Delete → Delete All Comments in Document |
   | hidden-text | Ctrl+Shift+8 shows it. Delete it, or select all → Font → clear Hidden if it should be visible |
   | white-text, tiny-text | select it (Ctrl+A shows highlighted white text) and delete it, or give it a normal colour and size |
   | broken-refs | Ctrl+A, F9 to update fields; the ones still broken point to deleted captions or bookmarks, so re-insert the reference |
   | stale-fields | Ctrl+A, F9; for the table of contents, "Update entire table" |
   | metadata, generator | File → Info → Check for Issues → Inspect Document → Document Properties and Personal Information → Remove All. Or set the author the user wants |
   | mixed-alphabet | retype the flagged words. Find & Replace with wildcards `[A-Za-z]` inside Cyrillic words finds the rest |
   | invisible-chars | Find & Replace: `^u8203` (zero-width space), `^u65279` (BOM), `^u8204`, `^u8205` → nothing |
   | placeholders | fill in or delete |
   | macros | File → Save As → Word Document (.docx) |
   | gost-* | Normal style: Times New Roman 14, 1.5 spacing, 1.25 cm first-line indent, justified; Layout → Margins → Custom: 30 / 15 / 20 / 20 mm, A4 |

   Do not edit the user's document unless they ask for it. If they do, work on a copy
   and run the checker again on the result.

4. **Report:** per file, the errors and warnings with location and a sample of the
   text, then what was fixed or what the user should fix, then "clean" or what is left.
   Quote samples briefly: the document may be confidential.

The checker covers the main text, headers, footers, footnotes, endnotes, comments and
properties. It does not render the document, so it cannot see text hidden behind an
image or a shape off the page, and it does not judge spelling or content.
