# PDF Studio

Éditeur PDF pour Windows 11 (Python, PySide6, PyMuPDF).

- **Lancer** : `dist\PDF Studio\PDF Studio.exe` (raccourci sur le Bureau).
- **Installer** : `dist\PDF-Studio-Setup-X.exe` (sans droits administrateur, dans le profil).
- **Reconstruire** : `build.bat` (exe, installeur et zip, environ 3 min ; nécessite Inno Setup 6).
- **Lancer depuis les sources** : `.venv\Scripts\python.exe run.py`.
- **Dépendances** (versions figées) : `.venv\Scripts\python.exe -m pip install -r requirements.txt`.

Mode d'emploi intégré : F1 ou Paramètres > Mode d'emploi.

## Fonctions
- Lecture : onglets multi-documents, miniatures, signets, recherche, zoom, impression, glisser-déposer, fichiers récents.
- Modifier : réécrire un paragraphe existant (retour à la ligne automatique), ajouter du texte, des images ou des liens, masquer en blanc, caviarder (zone ou recherche), recadrer, filigrane, numéros de page, aplatir.
- Commenter : surligner, souligner, barrer, notes, dessin libre, formes, flèches, tampons, avec la couleur, l'épaisseur et l'opacité réglables ; les annotations se déplacent, se modifient et se suppriment.
- Remplir et signer : remplissage des champs dans la page (Tab = champ suivant), coche, croix, date, signature dessinée, tapée ou importée (fond rendu transparent), création de champs, export et import JSON/CSV.
- Pages : pivoter, supprimer, dupliquer, extraire, réordonner (glisser les miniatures), insérer, fusionner, fractionner, format A4.
- Convertir : PDF vers Word, Excel, PowerPoint, images, texte, HTML ou Markdown ; images, Office, texte ou EPUB vers PDF (Office nécessite LibreOffice) ; OCR français/anglais.
- Protéger : mot de passe AES-256 et permissions, retrait de protection, compression, métadonnées.

## Tests
`.venv\Scripts\python.exe -m unittest discover tests` (réglages et fichiers séparés de ceux de l'utilisateur).

## Dépendances externes
- LibreOffice (C:\Program Files\LibreOffice) : uniquement pour Word/Excel/PowerPoint → PDF.
- OCR : les langues sont dans `tessdata\` (fra, eng), intégrées à l'exe.
