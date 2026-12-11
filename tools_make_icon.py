"""Génère assets/pdfstudio.ico à partir de l'icône dessinée par l'application."""
import sys
from PySide6.QtWidgets import QApplication
from app.icons import app_icon
app = QApplication(sys.argv)
app_icon().pixmap(256, 256).save("assets/pdfstudio.ico", "ICO")
app_icon().pixmap(256, 256).save("assets/pdfstudio.png", "PNG")
