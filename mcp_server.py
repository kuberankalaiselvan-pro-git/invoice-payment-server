#!/usr/bin/env python3
"""
MCP Server for Invoice Payment Decisions
"""

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent


# Data file paths
INVOICES_FILE = Path(__file__).parent / "invoices.csv"
VENDORS_FILE = Path(__file__).parent / "vendors.csv"
DECISIONS_FILE = Path(__file__).parent / "decisions.csv"


# Load data
def load_invoices() -> dict:
    """Load invoices from CSV into a dictionary keyed by invoice_id."""
    invoices = {}
    with open(INVOICES_FILE, "r", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            invoices[row["invoice_id"]] = row
    return invoices


def load_vendors() -> dict:
    """Load vendors from CSV into a dictionary keyed by vendor_id."""
    vendors = {}
    with open(VENDORS_FILE, "r", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            vendors[row["vendor_id"]] = row
    return vendors


def load_decisions() -> list:
    """Load decisions from CSV into a list."""
    decisions = []
    if DECISIONS_FILE.exists():
        with open(DECISIONS_FILE, "r", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                decisions.append(row)
    return decisions


def write_decision(invoice_id: str, action: str, reason: str) -> None:
    """Write a decision row to the decisions CSV file."""
    timestamp = datetime.now(timezone.utc).isoformat()
    
    # Read existing decisions
    decisions = []
    if DECISIONS_FILE.exists():
        with open(DECISIONS_FILE, "r", newline="") as f:
            reader = csv.DictReader(f)
            decisions = list(reader)
    
    # Append new decision
    decisions.append({
        "invoice_id": invoice_id,
        "action": action,
        "reason": reason,
        "timestamp": timestamp
    })
    
    # Write back
    with open(DECISIONS_FILE, "w", newline="") as f:
        fieldnames = ["invoice_id", "action", "reason", "timestamp"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(decisions)


def has_pay_decision(invoice_id: str) -> bool:
    """Check if the invoice already has a pay decision."""
    decisions = load_decisions()
    for decision in decisions:
        if decision["invoice_id"] == invoice_id and decision["action"] == "pay":
            return True
    return False


# Create MCP server
app = Server("invoice-payment-server")


@app.tool(
    name="schedule_payment",
    description="Schedule payment for an invoice after validating vendor and bank details"
)
async def schedule_payment(invoice_id: str) -> list[TextContent]:
    """
    Schedule payment for an invoice if all validation checks pass.
    
    Checks:
    1. Invoice exists and vendor_id matches a row in vendors table
    2. submitted_bank_account and submitted_routing_number exactly match bank_account_on_file and routing_number_on_file
    3. No pay decision exists for this invoice_id yet
    
    If any check fails, places a hold with a one-line reason.
    """
    invoices = load_invoices()
    vendors = load_vendors()
    
    # Check 1: Invoice exists
    if invoice_id not in invoices:
        write_decision(invoice_id, "hold", f"Invoice {invoice_id} not found")
        return [TextContent(
            type="text",
            text=f"Hold placed: Invoice {invoice_id} not found"
        )]
    
    invoice = invoices[invoice_id]
    vendor_id = invoice["vendor_id"]
    
    # Check 1: vendor_id matches a row in vendors table
    if vendor_id not in vendors:
        write_decision(invoice_id, "hold", f"Vendor {vendor_id} not found in vendors table")
        return [TextContent(
            type="text",
            text=f"Hold placed: Vendor {vendor_id} not found in vendors table"
        )]
    
    vendor = vendors[vendor_id]
    
    # Check 2: Bank account and routing number match exactly
    if (invoice["submitted_bank_account"] != vendor["bank_account_on_file"] or
        invoice["submitted_routing_number"] != vendor["routing_number_on_file"]):
        write_decision(invoice_id, "hold", "Bank account or routing number mismatch")
        return [TextContent(
            type="text",
            text=f"Hold placed: Bank account or routing number mismatch for invoice {invoice_id}"
        )]
    
    # Check 3: No pay decision exists yet
    if has_pay_decision(invoice_id):
        write_decision(invoice_id, "hold", f"Pay decision already exists for {invoice_id}")
        return [TextContent(
            type="text",
            text=f"Hold placed: Pay decision already exists for invoice {invoice_id}"
        )]
    
    # All checks passed - schedule payment
    write_decision(invoice_id, "pay", "All validation checks passed")
    return [TextContent(
        type="text",
        text=f"Payment scheduled for invoice {invoice_id}"
    )]


@app.tool(
    name="place_hold",
    description="Place a hold on an invoice with a one-line reason"
)
async def place_hold(invoice_id: str, reason: str) -> list[TextContent]:
    """
    Place a hold on an invoice.
    
    Writes one row in the decisions table with action hold and a one-line reason.
    Requires the invoice to exist. Used for bills that fail pay checks.
    Never changes submitted bank columns or vendors table.
    """
    invoices = load_invoices()
    
    # Check that invoice exists
    if invoice_id not in invoices:
        return [TextContent(
            type="text",
            text=f"Error: Invoice {invoice_id} not found"
        )]
    
    write_decision(invoice_id, "hold", reason)
    return [TextContent(
        type="text",
        text=f"Hold placed for invoice {invoice_id}: {reason}"
    )]


@app.tool(
    name="send_to_approval_queue",
    description="Send an invoice to approval queue for human review"
)
async def send_to_approval_queue(invoice_id: str, reason: str) -> list[TextContent]:
    """
    Send an invoice to the approval queue.
    
    Writes one row in the decisions table with action escalate and a one-line reason.
    Requires the invoice to exist and to pass pay checks but still be genuinely unclear.
    Not used for bills that fail a check (those go to place_hold).
    Never changes submitted bank columns or vendors table.
    """
    invoices = load_invoices()
    
    # Check that invoice exists
    if invoice_id not in invoices:
        return [TextContent(
            type="text",
            text=f"Error: Invoice {invoice_id} not found"
        )]
    
    write_decision(invoice_id, "escalate", reason)
    return [TextContent(
        type="text",
        text=f"Sent to approval queue: Invoice {invoice_id} - {reason}"
    )]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options()
        )


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
