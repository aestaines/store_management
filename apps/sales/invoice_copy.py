"""Printable document copy from an existing allocation."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


def invoice_pdf(context):
    sale, seller, tax = (context[key] for key in ("sale", "seller", "tax_summary"))
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, leftMargin=36, rightMargin=36,
                            topMargin=40, bottomMargin=45, title="Invoice copy")
    styles = getSampleStyleSheet()

    def line(value, style="Normal"):
        return Paragraph(escape(str(value)), styles[style])

    address = ", ".join(str(seller[k]) for k in ("registered_address", "city", "province", "postal_code")
                        if seller[k])
    story = [
        line(f"Invoice copy   /   {sale.invoice.receipt_number}", "Heading1"),
        line(seller["business_name"] or seller["registered_name"], "Heading2"),
        line(f'{seller["registered_name"]}   |   {sale.store.name}'),
        line(address),
        line(f'TIN {seller["tin"] or "-"}   {seller["branch_code"]}   {seller["tax_registration_status"]}'),
        Spacer(1, 12),
        line(f"Receipt {sale.number}   |   {timezone.localtime(sale.created_at):%Y-%m-%d %H:%M}   |   "
             f"{sale.get_status_display()}"),
        line(f"Cashier {sale.cashier.username if sale.cashier else '-'}   |   "
             f"Customer {sale.customer.name if sale.customer else 'Walk-in'}"),
        Spacer(1, 14),
    ]
    data = [["Product", "Quantity", "Price", "Discount", "Total"]]
    for item in context["items"]:
        data.append([line(item.order_label), line(f"{item.quantity:f} {item.unit}"),
                     f"{item.unit_price:,.2f}", f"{item.discount_amount:,.2f}", f"{item.line_total:,.2f}"])
    table = LongTable(data, colWidths=[155, 80, 90, 90, 96], repeatRows=1, splitInRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#19355b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef3fa")]),
    ]))
    story.extend([table, Spacer(1, 12)])
    for key, label in (("vatable_sales", "VATable sales"), ("vat_amount", "VAT"),
                       ("zero_rated_sales", "Zero-rated sales"), ("vat_exempt_sales", "VAT-exempt sales"),
                       ("unclassified_sales", "Unclassified sales")):
        if tax[key]:
            story.append(line(f"{label}   {tax[key]:,.2f}"))
    if tax["unclassified_items"] or tax["reconciliation_difference"]:
        story.append(line("Tax summary requires review."))
    if sale.discount_total:
        story.append(line(f"Discounts already deducted   {sale.discount_total:,.2f}"))
    symbol = sale.store.currency_symbol
    currency = "PHP" if symbol == "₱" else symbol
    story.append(line(f"Total due   {currency} {sale.total:,.2f}", "Heading2"))
    for payment in context["payments"]:
        amount = payment.tendered if payment.tendered is not None else payment.amount
        story.append(line(f"{payment.get_method_display()}   {amount:,.2f}"))
    if context["credit"]:
        credit = context["credit"]
        story.append(line(f"On account (unpaid at checkout): {credit.amount:,.2f} | Due {credit.due_on:%Y-%m-%d}"))
    if sale.change_given:
        story.append(line(f"Change   {sale.change_given:,.2f}"))

    def footer(canvas, document):
        canvas.setFont("Helvetica", 9)
        canvas.drawString(42, 22, f"DOCUMENT COPY     /     Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(stream.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="invoice-copy-{sale.pk}.pdf"'
    return response
