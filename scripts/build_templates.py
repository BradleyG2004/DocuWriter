"""Regenerate the bundled template library (src/docuwriter/templates/).

Each template ships with sample context documents so it can be filled out of the box.

    docker compose run --rm dev python scripts/build_templates.py
"""

import json
from pathlib import Path
import shutil
import tempfile

from docx import Document

from docuwriter.demo import build_demo_workspace

LIBRARY = Path(__file__).resolve().parents[1] / "src" / "docuwriter" / "templates"


def _doc(title: str, blocks: list[tuple[str, str]], path: Path, table: list[list[str]] | None = None) -> None:
    """blocks: ("h2", text) headings or ("p", text) paragraphs; optional table appended at the end."""
    document = Document()
    document.add_heading(title, level=1)
    for kind, text in blocks:
        if kind == "h2":
            document.add_heading(text, level=2)
        else:
            document.add_paragraph(text)
    if table:
        grid = document.add_table(rows=0, cols=len(table[0]))
        grid.style = "Table Grid"
        for row in table:
            cells = grid.add_row().cells
            for cell, value in zip(cells, row):
                cell.text = value
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def build_dat_cloud(root: Path) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as directory:
        template, contexts = build_demo_workspace(Path(directory))
        shutil.copy(template, root / "template.docx")
        (root / "context").mkdir(exist_ok=True)
        for path in contexts:
            shutil.copy(path, root / "context" / path.name)
    return {"title": "DAT — Cloud platform",
            "description": "Technical Architecture Document filled from infra specs and a security policy."}


def build_service_agreement(root: Path) -> dict[str, object]:
    _doc("Service Agreement", [
        ("p", "Agreement reference: <here>Agreement reference and signature date</here>"),
        ("h2", "1. Parties"),
        ("p", "<here>Identify the provider and the client with their legal names and registered addresses.</here>"),
        ("h2", "2. Scope of services"),
        ("p", "<here>Describe the services delivered under this agreement.</here>"),
        ("h2", "3. Deliverables & schedule"),
        ("p", "<here>List the deliverables and their delivery dates.</here>"),
        ("h2", "4. Fees & payment terms"),
        ("p", "<here>State the fees, invoicing schedule and payment terms.</here>"),
        ("h2", "5. Term & termination"),
        ("p", "<here>State the duration of the agreement and the termination notice period.</here>"),
        ("h2", "6. Service levels"),
    ], root / "template.docx", table=[
        ["Metric", "Commitment"],
        ["Availability", "<here>Monthly availability commitment</here>"],
        ["Support response time", "<here>Response time for critical incidents</here>"],
    ])
    _doc("Commercial proposal — Northwind Analytics", [
        ("p", "Provider: Northwind Analytics SAS, 12 rue de la Paix, 75002 Paris. Client: Contoso Retail Ltd, "
              "1 Market Street, London EC1. Proposal NW-2027-014 dated 8 January 2027."),
        ("p", "Northwind will design, build and run a customer analytics platform: data ingestion from the "
              "point-of-sale and e-commerce systems, a cloud data warehouse, and 12 executive dashboards."),
        ("p", "Deliverables: architecture blueprint (28 February 2027), data pipelines in production "
              "(30 April 2027), dashboards and training (31 May 2027)."),
        ("p", "Fees: fixed price of EUR 180,000 for the build phase, invoiced 30% at signature, 40% at "
              "pipelines go-live and 30% at final acceptance; run services EUR 6,500 per month. "
              "Invoices are payable within 30 days."),
        ("p", "The agreement runs for 24 months and renews yearly; either party may terminate with 90 days "
              "written notice. Availability commitment: 99.9% monthly. Critical incidents are acknowledged "
              "within 1 hour, 24/7."),
    ], root / "context" / "commercial_proposal.docx")
    return {"title": "Service agreement",
            "description": "Contract with scope, fees, term and an SLA table, filled from a commercial proposal."}


def build_product_spec(root: Path) -> dict[str, object]:
    _doc("Product Requirements — Smart Receipts", [
        ("h2", "1. Problem"),
        ("p", "<here>Describe the user problem and the evidence collected.</here>"),
        ("h2", "2. Target users"),
        ("p", "<here>Describe the target user segments.</here>"),
        ("h2", "3. Goals & success metrics"),
        ("p", "<here>List the goals and the metrics that define success.</here>"),
        ("h2", "4. Scope"),
        ("p", "<here>Describe what is in scope for the first release and what is out of scope.</here>"),
        ("h2", "5. Risks"),
        ("p", "<here>List the main risks and their mitigations.</here>"),
        ("h2", "6. Milestones"),
    ], root / "template.docx", table=[
        ["Milestone", "Date"],
        ["Beta", "<here>Beta release date</here>"],
        ["General availability", "<here>General availability date</here>"],
    ])
    _doc("User research synthesis", [
        ("p", "We interviewed 18 freelancers and 6 small-business accountants. 15 of 18 freelancers keep paper "
              "receipts in a shoebox and spend about 3 hours per month on expense reports; accountants receive "
              "receipts late and incomplete."),
        ("p", "Target users: freelancers and micro-businesses (fewer than 10 employees) in France, and their "
              "external accountants."),
    ], root / "context" / "user_research.docx")
    _doc("Kick-off meeting notes", [
        ("p", "Goal: let users photograph a receipt and get a categorised expense line in under 10 seconds. "
              "Success metrics: 60% of active users scan at least 5 receipts per month, OCR accuracy above 95% "
              "on amounts, NPS above 40."),
        ("p", "V1 scope: mobile capture, OCR of amount, date and merchant, export to CSV for accountants. "
              "Out of scope: bank synchronisation and multi-currency."),
        ("p", "Risks: OCR quality on crumpled receipts (mitigation: manual correction screen), GDPR on stored "
              "images (mitigation: EU hosting and 12-month retention)."),
        ("p", "Milestones: beta on 15 March 2027, general availability on 1 June 2027."),
    ], root / "context" / "kickoff_notes.docx")
    return {"title": "Product spec (PRD)",
            "description": "Product requirements document filled from user research and kick-off notes."}


BUILDERS = {"dat-cloud": build_dat_cloud, "service-agreement": build_service_agreement,
            "product-spec": build_product_spec}


def main() -> None:
    catalog = []
    for template_id, builder in BUILDERS.items():
        root = LIBRARY / template_id
        shutil.rmtree(root, ignore_errors=True)
        (root / "context").mkdir(parents=True)
        meta = builder(root)
        catalog.append({"id": template_id, **meta, "template": "template.docx",
                        "context": sorted(path.name for path in (root / "context").iterdir())})
    (LIBRARY / "catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(catalog)} templates to {LIBRARY}")


if __name__ == "__main__":
    main()
