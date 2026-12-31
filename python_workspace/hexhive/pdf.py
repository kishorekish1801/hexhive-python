"""Render documents from immutable SQL snapshots; no PDF is written to disk."""
from io import BytesIO
from html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import qr
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing

def rupees(value): return f"{value/100:,.2f}"
def p(value,style): return Paragraph(escape(str(value)).replace("\n","<br/>"),style)

def invoice_pdf(inv):
    output=BytesIO(); styles=getSampleStyleSheet()
    body=styles["BodyText"]; body.fontSize=9;body.leading=12
    heading=styles["Heading1"]; heading.alignment=1
    company,buyer=inv["company"],inv["buyer"]
    name="Quotation" if inv["kind"]=="quotation" else "Tax Invoice"
    story=[p(name,heading),Spacer(1,6)]
    col1="\n".join(str(company.get(k,"")) for k in ("name","address","gstin","state","phone","email") if company.get(k))
    col2=f"Document No.: {inv['number']}\nDate: {inv['date']}\n"+("Valid until: "+inv["valid_until"] if inv["kind"]=="quotation" else "Mode/Terms of Payment: Paid")
    customer="Buyer (Bill to)\n"+"\n".join(str(buyer.get(k,"")) for k in ("name","address","gstin","state","phone","email") if buyer.get(k))
    header=Table([[p(col1,body),p(col2,body)],[p(customer,body),""]],colWidths=[280,245])
    header.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.65,colors.black),("VALIGN",(0,0),(-1,-1),"TOP"),("SPAN",(0,1),(1,1)),("BOTTOMPADDING",(0,0),(-1,-1),8)]))
    story.append(header)
    rows=[["Sl.","Description","HSN/SAC","Qty","Rate","Per","Amount"]]
    for i,line in enumerate(inv["lines"],1):
        rows.append([str(i),p(line["description"],body),p(line["hsn"],body),str(line["quantity"]),rupees(line["rate"]),p(line["unit"],body),rupees(line["base"])])
    for key,title in [("cgst","CGST OUTPUT"),("sgst","SGST OUTPUT"),("igst","IGST OUTPUT")]:
        value=sum(x[key] for x in inv["lines"])
        if value: rows.append(["",title,"","","","",rupees(value)])
    rows.append(["","Total","","","","",rupees(inv["total"])])
    table=Table(rows,colWidths=[25,190,65,45,70,45,85],repeatRows=1)
    table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.6,colors.black),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("FONTNAME",(0,-1),(-1,-1),"Helvetica-Bold"),("FONTSIZE",(0,0),(-1,-1),9),("VALIGN",(0,0),(-1,-1),"TOP"),("ALIGN",(3,1),(-1,-1),"RIGHT"),("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]))
    story.extend([table,Spacer(1,12),p("Amount payable: INR "+rupees(inv["total"]),styles["Heading3"])])
    if company.get("bank"): story.extend([Spacer(1,8),p("Company bank details",styles["Heading3"]),p(company["bank"],body)])
    story.extend([Spacer(1,18),p("For "+company["name"]+" — Authorised signatory",body)])
    SimpleDocTemplate(output,pagesize=A4,leftMargin=35,rightMargin=35,topMargin=36,bottomMargin=36).build(story)
    return output.getvalue()

def certificate_pdf(row, verify_url):
    data=row["data"];output=BytesIO()
    doc=canvas.Canvas(output,pagesize=landscape(A4))
    width,height=landscape(A4)
    doc.setTitle("HexHive certificate "+data["certificate_no"])
    doc.setStrokeColor(colors.HexColor("#075B4B"));doc.setLineWidth(4)
    doc.rect(23,23,width-46,height-46,stroke=1,fill=0)
    doc.setLineWidth(.7);doc.rect(32,32,width-64,height-64,stroke=1,fill=0)
    doc.setFillColor(colors.HexColor("#075B4B"));doc.setFont("Helvetica-Bold",24)
    doc.drawCentredString(width/2,height-76,"HEXHIVE SOLUTIONS")
    doc.setFillColor(colors.black);doc.setFont("Helvetica-Bold",24)
    doc.drawCentredString(width/2,height-132,"CERTIFICATE OF COMPLETION")
    doc.setFont("Helvetica",12);doc.drawCentredString(width/2,height-160,"TO WHOMSOEVER IT MAY CONCERN")
    style=ParagraphStyle("cert",fontName="Helvetica",fontSize=15,leading=22,alignment=1)
    content=(f"This is to certify that <b>{escape(data['name'])}</b>, Register Number: <b>{escape(data['reg_no'])}</b>, from {escape(data['college'])}, has successfully completed the internship programme from {data['start_date']} to {data['end_date']}.<br/><br/>Internship Title: <b>{escape(data['topic'])}</b>.")
    para=Paragraph(content,style);w,h=para.wrap(width-140,250)
    while h>height-320 and style.fontSize>9:
        style.fontSize-=1;style.leading=style.fontSize*1.4;para=Paragraph(content,style);w,h=para.wrap(width-140,250)
    if h>height-320: raise ValueError("Certificate text is too long for one page.")
    para.drawOn(doc,70,height-190-h)
    doc.setFont("Helvetica",11);doc.drawString(55,108,"Date: "+data["issue_date"]);doc.drawString(55,90,"Certificate ID: "+data["certificate_no"][:85])
    doc.setFont("Helvetica-Bold",11);doc.drawRightString(width-55,108,data["signatory"][:80])
    doc.setFont("Helvetica",10);doc.drawRightString(width-55,90,"Technical Lead · HexHive Solutions")
    widget=qr.QrCodeWidget(verify_url);x1,y1,x2,y2=widget.getBounds();scale=75/(x2-x1)
    drawing=Drawing(75,75,transform=[scale,0,0,scale,0,0]);drawing.add(widget)
    renderPDF.draw(drawing,doc,width/2-37,48)
    doc.setFont("Helvetica",9);doc.drawCentredString(width/2,41,"Scan to verify")
    doc.showPage();doc.save();return output.getvalue()
