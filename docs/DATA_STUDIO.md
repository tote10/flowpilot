# Data Studio

Open **Data Studio** and drop a CSV, XLSX, or flat JSON array into **Upload a dataset**. Existing workspace files are also available from the file selector. Data Studio counts the records and columns and shows up to the first ten data rows. For Excel, select the worksheet you want to process. For CSV, open **CSV import settings** to choose the encoding or delimiter; an explicit delimiter takes precedence over detection.

**Column types and data quality** shows full-dataset missing counts. Type detection, duplicate counts, distinct counts, and filter suggestions use up to the first 500 records, with a separate sample byte budget for wide records. A filter lists at most 20 distinct sample values and accepts custom values. A type override changes suggestions and initial comparisons. Use a conversion step to change exported values. Leading-zero digit strings retain their original spelling.

Choose **Add step** to filter, rename, select, calculate, sort, group, or deduplicate. Click a step to edit it. Use the move and remove controls or **Undo**. Excluded columns disappear from subsequent selectors. A step that refers to an unavailable column must be corrected or disabled before export. **Combine datasets** supports append and exact-key inner and left joins. Join keys match on stored value and type. The join takes place before the processing steps. Prepare a separate file first when the join keys need cleaning.

**Preview result** runs the same operations on up to 500 records from each input range. It displays at most ten processed results; the preview's output count describes only that sample. Filters, deduplication, joins, sorting, and summaries can produce different full-run counts. **Run and export** sends the configured range to a worker; with **Advanced processing range** off, it processes the complete input datasets. To select a subset of the first input, enable **Advanced processing range** and set the skip count and record count. The second input remains complete. Execution details show measured record counts and export phase progress. You can cancel a queued or running execution, inspect a failed step, or replay after a transient failure. To change the steps or input, return to Data Studio or edit the saved workflow before submitting a new run.

## File and processing limits

- Uploads remain subject to the installation's existing per-file limit, 10 MiB by default. Studio has no fixed input record ceiling. Generated outputs use a configurable 64 MiB default ceiling and consume the existing workspace storage quota. Limits cause explicit failures before a partial export is published.
- The worker keeps intermediate relations and the export on temporary disk. Size worker temporary storage for concurrent executions. Each scratch database uses a configurable 256 MiB default ceiling for its tables and indexes. SQLite may also spill sorting work to temporary files. Studio uses the existing 180-second maximum workflow execution time.
- Studio accepts up to 256 columns by default; `STUDIO_MAX_COLUMNS` is configurable from 51 through 2,048. `STUDIO_SCRATCH_BYTES` defaults to 256 MiB, `STUDIO_EXPORT_BYTES` to 64 MiB, and `STUDIO_RECORD_BYTES` to 1 MiB. Their allowed ranges are 16 MiB–1 GiB, 1–512 MiB, and 64 KiB–16 MiB respectively. Workbooks retain the existing 24 MiB expanded input limit. XLSX output uses Excel’s worksheet and cell-length limits. JSON must be an array of flat objects. CSV accepts comma, semicolon, tab and pipe delimiters. Delimiter detection is used only when no delimiter is selected; single-column CSVs are supported. Automatic encoding accepts valid UTF-8 and BOM-marked UTF-16/32. Select CP1252 explicitly for Windows-1252 files; malformed UTF-8 and decoded NUL characters are rejected.
- Blank CSV lines are ignored. A record with fewer fields than its heading is padded with missing values. A record with extra fields fails with its data-record number and publishes no partial export. A trailing delimiter is an explicit empty field and still counts toward the record width.
- Deduplication uses the selected columns as one composite key and compares exact value types and values after earlier steps. It can keep the first or last duplicate with a fully populated key while preserving input order among retained records. Rows with `None`, empty strings, or whitespace-only values in any selected key column are preserved because their identity is ambiguous. Add trim or other normalization before deduplication when that should merge populated keys.
- Blank or duplicate headings can be handled by turning off the header setting, skipping the first record using an advanced range, and renaming the generated columns. Spreadsheet formulas are read as cached values when available. CSV exports neutralize formula-like text for safe opening in spreadsheet applications. XLSX exports preserve text cells as text.
- Type recognition uses common ISO date and timestamp formats. Currency and percentage recognition identifies formatting. It does not convert between currencies, guess ambiguous regional separators, or reinterpret percentage units without an explicit operation.
- Saved Studio workflows expect compatible files. The in-memory `csv.read` and table connectors remain bounded to explicit windows of up to 1,000 records per read and 256 columns per table. Use `studio.export` for complete file-backed CSV processing without a fixed 1,000-row ceiling.

## Why the old Studio stopped at 999 records

Studio used the bounded workflow table connectors. The UI and legacy preview accepted a 999-record window, the table connector capped rows at 1,000 including headings in several paths, and intermediate JSON had a 256 KiB node payload ceiling. The writer enforced a 128 KiB export ceiling. Increasing the UI input alone would have left the other ceilings in place. The Studio export connector now streams workspace files through disk-backed relational stages and records only counts and the file reference in execution history.

The export connector streams workspace files through disk-backed relational stages and records only counts and the file reference in execution history. Its row processing is bounded by the installation's upload, per-record, scratch-storage, execution-time and export-size settings rather than a fixed 1,000-record table size.

The prior UI could retain inspected columns after changing the worksheet or header setting. It also built later selectors by adding names from prior steps, without removing projected-out or renamed columns. That could offer `status` from a different schema and cause an unknown-column error at execution. The original customer execution payload is unavailable, so its exact trigger is unconfirmed. The current inspection keys include file, worksheet and parser options. Subsequent steps revalidate the actual schema after each enabled step, and both preview and export use the same parser. `region` is a valid heading.

## Local acceptance record

These were synthetic inputs submitted through HTTPS to a separate Docker installation. Expected results were computed independently and compared with downloaded CSV bytes, XLSX cells, or complete JSON objects.

| Dataset | Input records | Expected and actual exported records | Profile | Worker | Submission to downloaded result |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sales, semicolon CSV with Unicode, quoted commas and ISO dates | 100 | 52 | 0.05 s | 0.17 s | 4.85 s |
| Inventory, selected XLSX worksheet with text identifiers | 999 | 999 | 0.29 s | 0.81 s | 5.00 s |
| Employees, flat JSON with mixed values | 1,000 | 1,000 | 0.31 s | 0.32 s | 3.95 s |
| Financial transactions, joined against 9,234 keys, deduplicated, calculated and grouped | 10,000 | 2 exact aggregate rows | 0.11 s | 3.29 s | 7.64 s |
| Students, 4.08 MB UTF-16 pipe CSV with customer-defined headings, sorted descending | 100,000 | 100,000 | 0.72 s | 28.27 s | 28.70 s |
| Same student file, concurrent ascending sort | 100,000 | 100,000 | reused | 27.39 s | 27.75 s |

The two 100,000-record jobs overlapped on separate worker slots. The worker container's peak memory was 260 MiB including cache, with a 199 MiB pre-run reading. The largest child-process resident high-water mark was 147 MiB. The frontend image also built during the measurement. These are local observations for the tested workload.

The live run verified an advanced range that exported the final record, a malformed-row failure followed by a successful run, and cancellation observed during processing. The failed and cancelled executions published no file.

Chrome uploaded a separate 100,000-record employee CSV, profiled it on screen, previewed 500 records, and compared the complete 50,000-record filtered download byte for byte. The run took 9.22 seconds from clicking **Run and export** to displayed success. The 390-pixel viewport had no page overflow with the large dataset loaded. Two consecutive animation callbacks took 23.2 ms after returning to desktop width. That is a responsiveness spot check. Chrome also checked distinct suggestions, incompatible source switching, calculated-column discovery, validation after moving or removing a step, and recovery from an empty first worksheet. The backend suite passed 121 tests, the frontend suite passed five, and Chrome passed 18 product journeys and six Studio-mode journeys.

Run the dataset regression cases from `backend` with `uv run --locked pytest tests/test_studio.py`. The Chrome harness is `frontend/tests/product-browser.mjs`. Set `FLOWPILOT_STUDIO_ONLY=1`, `FLOWPILOT_TEST_ORIGIN` to a loopback installation, and `FLOWPILOT_TEST_ACCOUNT` to a synthetic account fixture. The harness creates isolated workspaces and compares downloaded files.
