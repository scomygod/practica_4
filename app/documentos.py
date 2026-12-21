from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

def pdf(titulo, lineas, barras=None):
    salida = BytesIO()
    estilos = getSampleStyleSheet()
    contenido = [Paragraph(escape(titulo),estilos["Title"])]
    for linea in lineas:
        contenido += [Paragraph(escape(str(linea)),estilos["BodyText"]),Spacer(1,5)]
    if barras:
        contenido.append(createBarcodeDrawing("Code128",value=barras,barHeight=36,humanReadable=True))
    SimpleDocTemplate(salida).build(contenido)
    return salida.getvalue()
