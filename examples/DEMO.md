# Demonstrate FlowPilot

Sign in to a dedicated demo workspace as an editor or owner. Run these examples with the supplied synthetic files. The template library can upload each sample from its setup page. Workflow execution details show each step and link to stored outputs.

| Demo | Steps | Expected result |
| --- | --- | --- |
| Data Studio | Upload [customers.csv](samples/customers.csv). Review the automatically detected columns, filter `status` equal to `active`, trim names, deduplicate on `email`, and select the `email` and `name` columns. Preview, save the workflow and run a CSV export. | Three input records and one output record. Columns `email,name` and row `ada@example.test,Ada`. |
| First-customer cleanup | In Data Studio, upload [first-customer-cleanup.csv](samples/first-customer-cleanup.csv). Trim and lowercase `Customer Email`; trim `Full name (preferred)` and `Status`; keep active rows with a nonempty email; deduplicate on `Customer Email`; select the email and name columns. Preview, save, and export CSV. | Eight input records and four output records, byte-matching [first-customer-cleanup.expected.csv](samples/first-customer-cleanup.expected.csv). |
| Order routing | Under **Templates**, run **Route incoming orders** with `{"order_id":"O-101","priority":"high"}`. Open the saved workflow and run again with `priority` set to `normal`. | `O-101` routes to `expedite` on the first run and `standard` on the second. |
| PDF and reporting | Run **Create an invoice summary PDF** with **Use sample file**. Download `invoice-summary.pdf` from the result or from **Files**. | A one-page PDF contains invoice `INV-1042`, total `1240.50` and currency `USD`. |
| English OCR | [Enable the local OCR profile](../docs/PRODUCT_FUNCTIONALITY.md#enable-local-ocr). Open **Read a scanned invoice**, select **Use sample file**, and run it. | Invoice reference `INV-1042`, amount `1240.50`, currency `USD`. Verify the fields against the scanned source. |
| Email extraction | Run **Extract email attachments** with the included [report.eml](samples/report.eml). | Subject `Customer export` and one stored attachment, `customers.csv`. |
| Outbound email | Point the installation at a controlled TLS SMTP capture relay with external forwarding disabled. Add a workspace SMTP credential and run **Verify an SMTP connection** from the workflow editor. Then open **Templates → Email setup** and run a test message with the generated PDF attached. | The relay accepts one message for the synthetic recipient and captures `invoice-summary.pdf`. Verify message and attachment in the relay. |

See the [SMTP guide](../docs/SMTP.md) for relay configuration, credentials and attachment limits. If you skip relay configuration, the email extraction demo works with the included EML file alone.
