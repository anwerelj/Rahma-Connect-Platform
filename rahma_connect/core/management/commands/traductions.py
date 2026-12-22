"""
python manage.py traductions : vérifie et compile les traductions (BF12).

Remplace makemessages / compilemessages, qui exigent GNU gettext (absent de Windows) :
- liste les textes marqués dans le code (_("..."), {% translate %}) sans traduction ;
- compile core/locale/<langue>/LC_MESSAGES/django.po en django.mo (à versionner aussi).

Le texte français est l'identifiant. Pour traduire : ajouter msgid / msgstr dans le .po,
lancer la commande, puis redémarrer le serveur. Les pluriels gettext ne sont pas gérés.
"""

import ast
import re
import struct
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils.translation.template import templatize

CORE = Path(__file__).resolve().parents[2]
LANGUES = ("ar",)

_FONCTIONS = {"_", "gettext", "gettext_lazy"}
_CHAINE = r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*\""""
_APPEL_TEMPLATE = re.compile(rf"\b(?:gettext|_)\(\s*u?({_CHAINE})\s*\)")


def chemin_po(langue):
    return CORE / "locale" / langue / "LC_MESSAGES" / "django.po"


def textes_du_code():
    """{texte: fichier} de tous les textes à traduire dans core/ (Python et templates)."""
    textes = {}
    for fichier in sorted(CORE.rglob("*.py")):
        if "migrations" in fichier.parts or fichier.name == "tests.py":
            continue
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8-sig"))):
            if (isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name) and noeud.func.id in _FONCTIONS
                    and noeud.args and isinstance(noeud.args[0], ast.Constant)):
                textes.setdefault(noeud.args[0].value, fichier.relative_to(CORE).as_posix())
    for fichier in sorted((CORE / "templates").rglob("*.html")):
        for appel in _APPEL_TEMPLATE.finditer(templatize(fichier.read_text(encoding="utf-8-sig"))):
            textes.setdefault(ast.literal_eval(appel[1]), fichier.relative_to(CORE).as_posix())
    return textes


def lire_po(chemin):
    """{msgid: msgstr} d'un fichier .po (l'en-tête a pour msgid une chaîne vide)."""
    entrees, champ, msgid, msgstr = {}, None, None, ""

    def ranger():
        if msgid is None:
            return
        if msgid in entrees:
            raise CommandError(f"Texte en double dans {chemin.name} : {msgid}")
        entrees[msgid] = msgstr

    for numero, ligne in enumerate(chemin.read_text(encoding="utf-8").splitlines(), 1):
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        mot, _sep, reste = ligne.partition(" ")
        if mot == "msgid":
            ranger()
            champ, msgid, msgstr = "msgid", ast.literal_eval(reste), ""
        elif mot == "msgstr":
            champ, msgstr = "msgstr", ast.literal_eval(reste)
        elif ligne.startswith('"') and champ == "msgid":
            msgid += ast.literal_eval(ligne)
        elif ligne.startswith('"') and champ == "msgstr":
            msgstr += ast.literal_eval(ligne)
        else:
            raise CommandError(f"{chemin.name}, ligne {numero} : syntaxe non gérée ({ligne})")
    ranger()
    return entrees


def compiler(entrees):
    """Contenu binaire du .mo (format GNU gettext) ; les textes non traduits sont omis."""
    paires = sorted((k.encode(), v.encode()) for k, v in entrees.items() if v)
    debut_index, debut_donnees = 28, 28 + 16 * len(paires)
    index, donnees = [], b""
    for colonne in (0, 1):
        for paire in paires:
            index.append(struct.pack("<2I", len(paire[colonne]), debut_donnees + len(donnees)))
            donnees += paire[colonne] + b"\0"
    entete = struct.pack("<7I", 0x950412DE, 0, len(paires), debut_index, debut_index + 8 * len(paires), 0, 0)
    return entete + b"".join(index) + donnees


class Command(BaseCommand):
    help = "Vérifie les traductions manquantes et compile les fichiers .po (sans GNU gettext)."

    def handle(self, *args, **options):
        textes = textes_du_code()
        for langue in LANGUES:
            po = chemin_po(langue)
            entrees = lire_po(po)
            po.with_suffix(".mo").write_bytes(compiler(entrees))
            manquants = [t for t in textes if not entrees.get(t)]
            inutiles = [t for t in entrees if t and t not in textes]
            self.stdout.write(f"{langue} : {len(textes) - len(manquants)} / {len(textes)} textes traduits, .mo compilé.")
            for texte in manquants:
                self.stdout.write(self.style.WARNING(f'  manquant ({textes[texte]}) : "{texte}"'))
            for texte in inutiles:
                self.stdout.write(f'  inutilisé : "{texte}"')
