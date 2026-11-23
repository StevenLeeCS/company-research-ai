# Company Research Toolkit — English Preview

Version: 1.4.3+en.1. Experimental English fork of the 1.4.3 working snapshot.

Open this folder in an AI agent with web access, local file access and Python execution. Say:

> Read README.md and research IAS, using https://integralads.com as the starting website. Produce the English report and the separate research record.

This preview researches foreign companies while retaining the existing geographic scope: **commercial market coverage excludes China, Hong Kong and Macao**. This is not an automatic "outside the company's home country" rule. US operations of a US company therefore remain in scope. Actual operating facilities can include China. Reported international revenue retains the issuer's explicit geographic definition; it is not silently relabelled as revenue outside China.

## Agent workflow

1. Explain usage only when the user asks about usage. Reviewing an existing report does not authorize rewriting it. For new research, confirm the intended company, brand or business and starting website. Ask once whether the user has supplementary material; wait for the material or an explicit "none". Reuse an answer already provided for this batch.
2. Use Python 3.11+ and a local virtual environment. The agent handles setup:

   ```text
   python -m venv .venv
   python -m pip install -e .
   python -m company_research --help
   ```

   Replace `python` in the last two commands with the virtual environment interpreter (`.venv/Scripts/python.exe` on Windows, `.venv/bin/python` elsewhere). Check that `company_research` is imported from this folder. The only direct dependency is `jsonschema==4.26.0`. Do not reuse an installation from the Chinese toolkit.

3. Write a UTF-8 JSON input, for example:

   ```json
   {"name_en":"IAS","official_website":"https://integralads.com","company_type":"Service provider","industry_level1":"Marketing","industry_level2":"Advertising verification","logo_url":""}
   ```

   The input keys are `name_en`, optional `name_zh`, `official_website`, `company_type`, `industry_level1`, `industry_level2`, `logo_url`. Header values are user-owned: do not research, invent or change them. Classification and logo can be left empty. CSV accepts the same keys, or `Company name`, `Official website`, `Company type`, `Primary category`, `Secondary category`, `Logo URL`, `Supplementary material`. Do not modify the user's original input.

4. Prepare a fresh batch:

   ```text
   python -m company_research prepare-batch --input company.json --out-dir results/test-01 --as-of 2026-11-06
   ```

   For CSV use `--csv companies.csv`; for a single company's supplementary text use `--supplementary-file material.txt`. Without `--out-dir` a fresh dated batch is created. Without `--as-of`, the current date in Asia/Shanghai is used. User-specified dates take precedence. CLI options are identical to the Chinese toolkit.

5. Read `batch.json`, each record's `task/` guide, and the shared versioned research prompt referenced by the batch. On first use read the generated research and process schemas/templates; then consult only relevant nodes. Fill `records/<record>/research-result.json` and `research-process.json`. A template is not a completed report. Complete the required focused business review described in the prompt before export. Reuse the shared prompt and already-read evidence within the same version.
6. Validate and export:

   ```text
   python -m company_research export-batch --batch results/test-01/batch.json
   ```

   Fix genuine errors, keep honest missing fields and rerun. Exit 0 means the batch exported successfully; 2 means validation or row errors; 3 indicates file-access failures. Export does not browse or independently verify facts. A `partial` report is valid when limitations are explicit. Existing delivered files are protected against accidental replacement.

## Files and outputs

- `json/`, `html/`: public company report, with matching names.
- `process/json/`, `process/html/`: separate public research record. The report does not embed or link to this record.
- `records/`: task inputs, working research, validation and internal research records. These are not website content.
- `_resources/prompts/`: content-addressed prompt snapshots shared by batches; preserve them for reproducibility.

The runtime, schemas, research prompt, small classification reference and static page assets are the complete kit. The distributable contains no development instructions, tests, plans, examples, real company reports, credentials or environment.

## Preview boundaries

- Public reports and research records use `en`; countries, continents, descriptions, dates and page controls are English. Preserve actual brand names and original source titles.
- JSON keys remain stable for this experiment. The legacy field `entity.name_zh` is the required primary entity-name slot and may contain the English name; it does not request an invented Chinese name. Input `name_zh` can be empty. `legal_name_zh`, when used, stores the verified legal name in this preview, without requiring a Chinese translation.
- Financial values retain their original currency and scale in JSON. The page may display an equivalent ISO-currency amount in millions or billions. No currency conversion is implied.
- The ten information fields, independent research record, bounded review, source rules and citation structure remain. Do not add metrics to the fixed grid. For a platform, transaction volume, money pledged or creators' receipts are not company revenue.
- Foreign groups need explicit scope. Researching a Google business must not silently substitute Alphabet's group metrics. A third-party project on a crowdfunding platform is not thereby an owned brand or self-supplied product.
- English page typography is adapted from the existing reading layout. Research quality still needs real-company trials; offline smoke checks are not evidence of model accuracy, speed or token savings.

Some inherited low-level validation diagnostics may still be Chinese in this preview; stable error codes and paths remain. The agent should explain them to the reader in English. This does not change the English report schema or public page language.
