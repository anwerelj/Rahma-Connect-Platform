"""QR code unique d'un don (BF11) — partagé par le web et l'API."""

import qrcode
import qrcode.image.svg


def qr_code_don_svg(don, url_detail):
    """Image SVG du QR code d'un don : sa référence et le lien vers sa fiche."""
    img = qrcode.make(
        f"{don.ref} | {url_detail}",
        image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
    )
    return img.to_string()
