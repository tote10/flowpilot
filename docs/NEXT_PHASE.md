# Configurable automation

FlowPilot uses the same workflow engine for templates, guided tools and the advanced editor. A guided tool turns its settings into ordinary connector nodes. A dataset preview runs the same parsers and table operations with workspace-scoped access. Previewing creates no workflow, execution or file artifact.

## Data studio

1. Open **Data studio**. Upload or select a CSV, XLSX or JSON file. CSV uses UTF-8. XLSX supports worksheet selection. JSON uses an array of flat records with scalar or null values.
2. Set **Skip input records** and **Records to process**, then choose **Inspect input**. Choose **First row contains column headings** for a headed CSV or workbook. For a headerless dataset the generated names are Column 1, Column 2, and so on. Inspect again after changing sheet or header settings. Type hints use values in the selected window. Text identifiers with leading zeros remain text.
3. Optionally inspect a second file and choose append, keep matches, or keep all first-file rows. Append requires matching heading names and order. Join compares exact typed keys and excludes blank keys. Both sources require headings.
4. Add processing steps. Use nested filters, required fields, duplicate removal, text normalization, filling and replacing values, type conversion, column selection and renaming, splitting and combining, arithmetic, grouping and sorting. Select output columns in the desired order. Use **Preview result** after changing the steps.
5. Choose CSV, XLSX or JSON and an output name. **Save workflow** keeps the processing configuration. **Run and export** executes it and provides a download in the result view. Reopen the saved workflow and use **Run → Input file** with a compatible file. A two-source workflow also asks for a second file.

The editor's advanced input window is optional; when it is off, file-backed Studio processes the complete dataset within the installation's upload, column, per-record, scratch, export and execution-time limits. The in-memory workflow table connectors still use explicit windows of up to 1,000 data records and support up to 256 columns. Studio previews process up to 500 records from each input and display at most ten rows, so preview output counts can differ from full execution. When combining files the input count is the size of the combined table. Exports leave source files intact.

## Document tools

Open **Templates → Document tools** to extract selectable text or compose pages. Page lists are one-based, in the order entered. Leave a list blank to use every page. Select parts of one file to split, or add up to eight sources to merge. The composed file is capped at 100 pages and 8 MiB from at most 16 MiB of source files, subject to the workspace storage limit.

Use **Add extraction field** to name a value and enter the literal text immediately before it. An optional stopping marker limits the field on the same line. A missing or ambiguous optional match yields a warning and a null value. Mark a field required if a missing or ambiguous value should fail the step. Use the extracted value in later steps. **Read text-aligned tables** uses recognizable spaces, pipes or tabs and an expected column count. It lists skipped lines and pages without matching rows. Literal text extraction uses selectable PDF text. Use the optional English OCR action to recognize scans. AI remains a separate integration.

Use **Templates → Generate a PDF** for text, layout, branding and a content preview. In the editor, the **PDF render** connector also accepts conditional sections, repeating text and tables with automatic pagination. Configure page size, orientation, margins, type size, headers, footers, page numbers, and a stored PNG or JPEG logo. Network images are outside the connector. The generated file can be downloaded, passed to a later node or used as an attachment within the relay connector limits.

## Integrations

Use a connector field’s **Use a value from an earlier step** selector to map an upstream node or one of its named outputs. The list follows graph connections. A skipped conditional path can still produce a missing value at runtime. Nested forms expose connector arrays and objects where their schemas describe the required shape. Advanced JSON remains available.

HTTP and integration steps can opt into **Expose result for a recovery branch**. A following Condition can check the step’s `ok` output. Successful results appear under `value`. Handled failures are identified as such and include `error`. Retry limits apply before that branch runs. Execution cancellation, deadlines and output resource limits still terminate or stop execution according to existing behavior.

Open **Templates → Email setup** to configure an email, choose attachments and confirm destinations. See [workflow email](SMTP.md) for TLS modes, CC and BCC, Gmail app passwords and a connection check that sends no message. Credential creation and connection verification are separate actions.

## Verification and next work

- Backend verification passed 104 tests plus Ruff lint and format checks. The frontend passed five component tests, ESLint, route type generation, TypeScript and the production build.
- Chrome on localhost ran Data studio with a dropped synthetic CSV, a bounded preview, a typed filter and a byte-checked Unicode JSON download. It also checked PDF generation, extraction from the stored PDF, the email confirmation requirement and a real handled connector failure. The English-only OCR image was verified separately against a scanned sample. No external email or provider request was made.
- The full localhost browser regression also passed account and workspace setup, spreadsheet processing, workflow editing, schedules, credential metadata, direct OCR and scanned invoices, file handling, role and API key management, tenant switching, and phone and keyboard journeys. The existing guided CSV journey took six actions and displayed success after 4.59 seconds in this run.
- The updated application uses the existing database schema and does not require a migration. See [local startup and inspection](LOCAL_APPLICATION_REPAIR.md#local-inspection).

| Milestone | Local commits |
| --- | --- |
| English-only OCR | `66f5d9d` |
| Table pipelines, JSON files and Data studio | `5e68e83`, `31c73d2`, `5a7e273`, `2b4496b` |
| PDF composition, extraction and rendering | `1ba0b7f`, `96e039d` |
| SMTP and guided email setup | `adfaf30`, `8187986` |
| Visual mappings and recovery branches | `0e6f4e6`, `5490171`, `50c80cb` |
| Live browser regression coverage | `c253379` |

A small manual check is to upload a UTF-8 CSV with headings `rack,magnitude,note` and rows `Å,2,keep` and `B,1,skip`. Add a numeric **At least** filter for `magnitude` with value 2. Preview should show one result. Select JSON and run the workflow. The download should contain one record with `rack` equal to `Å` and `note` equal to `keep`.

The next studio milestone is to add typed guided run inputs for values other than files, using the existing connector schemas and mapping controls. PDF rendering uses structured layouts. Text-aligned tables require a known column count. Changing input schemas can require remapping. General batch orchestration and live external provider verification remain outstanding.
