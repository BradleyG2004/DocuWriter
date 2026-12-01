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


def build_purchase_order(root: Path) -> dict[str, object]:
    # All people, companies and identifiers below are fictitious.
    item_rows = [["Item", "Quantity", "Unit price (EUR, excl. VAT)", "Line total (EUR, excl. VAT)"]]
    for line in range(1, 5):
        item_rows.append([f"<here>Reference and description of line {line} of the order request</here>",
                          f"<here>Quantity of line {line}</here>",
                          f"<here>Unit price of line {line}</here>",
                          f"<here>Line total of line {line}</here>"])
    _doc("Purchase Order", [
        ("p", "PO number: <here>Purchase order number</here> · Date: <here>Order date</here>"),
        ("h2", "1. Buyer"),
        ("p", "Name: <here>Full name and job title of the buyer</here>"),
        ("p", "Company: <here>Company name and VAT number</here>"),
        ("p", "Contact: <here>Email address and phone number of the buyer</here>"),
        ("p", "Billing address: <here>Billing address of the buyer</here>"),
        ("h2", "2. Delivery"),
        ("p", "Delivery address: <here>Delivery address and opening hours</here>"),
        ("p", "Requested delivery date: <here>Requested delivery date</here>"),
        ("h2", "3. Ordered items"),
    ], root / "template.docx", table=item_rows)
    # Totals and terms follow the table.
    document = Document(root / "template.docx")
    document.add_heading("4. Totals & payment", level=2)
    document.add_paragraph("Subtotal (excl. VAT): <here>Subtotal excluding VAT</here>")
    document.add_paragraph("VAT (20%): <here>VAT amount</here>")
    document.add_paragraph("Total (incl. VAT): <here>Total including VAT</here>")
    document.add_paragraph("Payment terms: <here>Payment terms and method</here>")
    document.save(root / "template.docx")

    _doc("Customer profile — Claire Martin", [
        ("p", "Full name: Claire Martin. Job title: Procurement Manager at Atelier Lumen SAS."),
        ("p", "Company: Atelier Lumen SAS, interior lighting design studio. VAT number: FR 12 345678901. "
              "Customer ID: CUST-0427."),
        ("p", "Email: claire.martin@atelier-lumen.example. Phone: +33 1 23 45 67 89."),
        ("p", "Billing address: Atelier Lumen SAS, 18 rue des Artisans, 69002 Lyon, France."),
        ("p", "Delivery address: Atelier Lumen workshop, 5 impasse des Verriers, 69007 Lyon, France. "
              "Deliveries accepted Monday to Friday, 8:30 to 17:00."),
        ("p", "Preferences: requested delivery date 20 February 2027; payment by bank transfer."),
    ], root / "context" / "customer_profile.docx")

    _doc("Invoice items — order request #2027-031", [
        ("p", "Order request 2027-031 dated 3 February 2027, sent by Claire Martin (Atelier Lumen SAS). "
              "Purchase order number to issue: PO-2027-0031."),
        ("p", "Prices are in euros, excluding VAT. VAT rate: 20%."),
    ], root / "context" / "invoice_items.docx", table=[
        ["Line", "Reference", "Description", "Quantity", "Unit price", "Line total"],
        ["Line 1", "LMP-220", "Brass pendant lamp, 220 mm", "12", "145.00", "1,740.00"],
        ["Line 2", "LED-E27-8W", "Warm white LED bulb E27, 8 W", "40", "6.50", "260.00"],
        ["Line 3", "CBL-TXT-5M", "Textile cable, black, 5 m roll", "6", "18.90", "113.40"],
        ["Line 4", "DIM-RT-01", "Rotary wall dimmer, 300 W", "8", "34.00", "272.00"],
    ])
    document = Document(root / "context" / "invoice_items.docx")
    document.add_paragraph("Subtotal excluding VAT: EUR 2,385.40. VAT (20%): EUR 477.08. "
                           "Total including VAT: EUR 2,862.48.")
    document.add_paragraph("Payment terms: 30 days from invoice date, by bank transfer "
                           "(IBAN FR76 0000 0000 0000 0000 0000 000, fictitious).")
    document.save(root / "context" / "invoice_items.docx")
    return {"title": "Purchase order",
            "description": "Order form filled from a customer profile and a list of invoice items."}


BUILDERS = {"dat-cloud": build_dat_cloud, "service-agreement": build_service_agreement,
            "product-spec": build_product_spec, "purchase-order": build_purchase_order}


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
