"""Generate a self-contained demonstration workspace (DAT Cloud use case).

The template is a Technical Architecture Document (DAT) with <here> zones; the
context folder holds the infrastructure specs and security policy it should be
filled from. "Disaster recovery" is deliberately absent from the context so the
RAG confidence badge has a low-context case to show.
"""

from pathlib import Path

from docx import Document


def _build_template(path: Path) -> None:
    document = Document()
    document.add_heading("DAT — Cloud Platform", level=1)
    document.add_paragraph("Technical Architecture Document · Version 1.0 · Status: Draft")
    sections = [
        ("1. Overview", "Overview: <here>Summarize the platform purpose, users and scope.</here>"),
        ("2. Hosting & architecture",
         "Architecture: <here>Describe the containerized architecture and where it is hosted.</here>"),
        ("3. Data persistence", "Data: <here>Describe the database and the data persistence strategy.</here>"),
        ("4. Security", "Controls: <here>Describe the security controls: encryption, authentication, secrets.</here>"),
        ("5. Observability", "Monitoring: <here>Describe how metrics, logs and traces are collected.</here>"),
        ("6. Disaster recovery", "Targets: <here>State the RTO and RPO targets and the backup policy.</here>"),
    ]
    for heading, body in sections:
        document.add_heading(heading, level=2)
        document.add_paragraph(body)
    document.add_heading("7. Interfaces", level=2)
    table = document.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.rows[0].cells[0].text = "Component"
    table.rows[0].cells[1].text = "Protocol"
    row = table.add_row().cells
    row[0].text = "Public API gateway"
    row[1].text = "<here>Protocol exposed by the API gateway</here>"
    row = table.add_row().cells
    row[0].text = "<here>Name of the relational database</here>"
    row[1].text = "<here>Protocol used for database connections</here>"
    document.save(path)


def _build_infrastructure_specs(path: Path) -> None:
    document = Document()
    document.add_heading("AWS infrastructure specifications", level=1)
    document.add_paragraph(
        "The Cloud Platform is an internal self-service portal used by 40 product teams to provision "
        "environments and track their cloud costs. It is fully containerized: each service ships as a "
        "Docker image and runs on Amazon EKS (Kubernetes) in the eu-west-3 (Paris) region, across three "
        "availability zones, inside a private VPC."
    )
    document.add_paragraph(
        "Persistent data is stored in Amazon RDS for PostgreSQL 15 (Multi-AZ). Services connect to the "
        "database over the PostgreSQL wire protocol with TLS enforced. Object storage uses Amazon S3."
    )
    document.add_paragraph(
        "Public traffic enters through an Application Load Balancer and an API gateway exposing a REST "
        "API over HTTPS. Internal service-to-service calls use gRPC inside the cluster."
    )
    document.add_paragraph(
        "Observability: metrics are scraped by Prometheus and visualised in Grafana; logs are shipped "
        "with Fluent Bit to OpenSearch; distributed traces use OpenTelemetry with a 10% sampling rate."
    )
    document.save(path)


def _build_security_policy(path: Path) -> None:
    document = Document()
    document.add_heading("Security policy", level=1)
    document.add_paragraph(
        "All traffic is encrypted in transit with TLS 1.2 or higher; data at rest is encrypted with "
        "AWS KMS customer-managed keys. API authentication relies on short-lived JWT access tokens "
        "(15 minutes) issued by the corporate OpenID Connect provider."
    )
    document.add_paragraph(
        "Secrets are stored in AWS Secrets Manager and rotated every 30 days. Access to PostgreSQL is "
        "restricted to the application subnets and every administrative session is audited."
    )
    document.save(path)


def build_demo_workspace(session_dir: Path) -> tuple[Path, list[Path]]:
    context_dir = session_dir / "context"
    input_dir = session_dir / "tocomplete"
    context_dir.mkdir(parents=True, exist_ok=True)
    input_dir.mkdir(parents=True, exist_ok=True)

    template = input_dir / "DAT_Template_Cloud.docx"
    _build_template(template)
    specs = context_dir / "aws_infrastructure_specs.docx"
    _build_infrastructure_specs(specs)
    security = context_dir / "security_policy.docx"
    _build_security_policy(security)
    return template, [specs, security]
