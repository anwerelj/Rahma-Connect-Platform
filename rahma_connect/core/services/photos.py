"""
Photos des dons (BF2).

Chaque photo envoyée (web ou mobile) est :
- limitée en taille (DON_PHOTO_MAX_OCTETS) et en format (JPEG, PNG, WEBP) ;
- ouverte avec Pillow pour vérifier que c'est vraiment une image ;
- redimensionnée (DON_PHOTO_MAX_PIXELS) et ré-encodée en JPEG, ce qui
  supprime les métadonnées EXIF (dont la position GPS du téléphone).
"""

from io import BytesIO

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _
from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import ActionRefusee

FORMATS_ACCEPTES = {"JPEG", "PNG", "WEBP"}
# Protection contre les "bombes de décompression" (images énormes une fois décodées).
Image.MAX_IMAGE_PIXELS = 40_000_000


def preparer_photo(fichier):
    """Valide et nettoie une photo envoyée. Renvoie un ContentFile JPEG."""
    max_octets = settings.DON_PHOTO_MAX_OCTETS
    if fichier.size > max_octets:
        raise ActionRefusee(_("La photo dépasse la taille maximale (%(mo)s Mo).") % {"mo": max_octets // (1024 * 1024)})
    try:
        fichier.seek(0)
        image = Image.open(fichier)
        if image.format not in FORMATS_ACCEPTES:
            raise ActionRefusee(_("Format de photo non accepté (JPEG, PNG ou WEBP uniquement)."))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ActionRefusee(_("Le fichier envoyé n'est pas une image valide."))

    image = ImageOps.exif_transpose(image)  # garde la bonne orientation avant de supprimer l'EXIF
    if image.mode != "RGB":
        fond = Image.new("RGB", image.size, (255, 255, 255))
        rgba = image.convert("RGBA")
        fond.paste(rgba, mask=rgba.split()[-1])
        image = fond
    cote = settings.DON_PHOTO_MAX_PIXELS
    image.thumbnail((cote, cote))

    sortie = BytesIO()
    image.save(sortie, format="JPEG", quality=85, optimize=True)
    return ContentFile(sortie.getvalue(), name="photo.jpg")
