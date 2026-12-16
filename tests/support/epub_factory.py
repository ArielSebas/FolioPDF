"""EPUB mínimos y válidos (EPUB 2 con NCX) construidos en memoria para las pruebas."""
from __future__ import annotations

import io
import zipfile
from collections.abc import Mapping, Sequence

CONTAINER_XML = (
    '<?xml version="1.0"?>'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="OEBPS/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)

DRM_ENCRYPTION_XML = (
    '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
    '<EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
    '<KeyInfo xmlns="http://www.w3.org/2000/09/xmldsig#">'
    '<resource xmlns="http://ns.adobe.com/adept"/></KeyInfo>'
    '<CipherData><CipherReference URI="OEBPS/c0.xhtml"/></CipherData>'
    "</EncryptedData></encryption>"
)


def font_obfuscation_xml(algorithm: str = "http://www.idpf.org/2008/embedding") -> str:
    return (
        '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
        f'<EncryptionMethod Algorithm="{algorithm}"/>'
        '<CipherData><CipherReference URI="OEBPS/fuente.otf"/></CipherData>'
        "</EncryptedData></encryption>"
    )


def chapter_body(index: int, paragraphs: int) -> str:
    text = "".join(
        f"<p>¿Párrafo {n} del capítulo {index + 1}? ¡Acción, canción y niño! áéíóú ñ "
        + "texto de relleno " * 25
        + "</p>"
        for n in range(paragraphs)
    )
    return f'<h1 id="inicio">Capítulo {index + 1}</h1>{text}'


def build_epub(
    *,
    title: str = "Libro de prueba ñandú",
    author: str = "Autora Peñalosa",
    chapters: int = 3,
    paragraphs: int = 30,
    bodies: Sequence[str] | None = None,
    extra_files: Mapping[str, bytes | str] | None = None,
    include_container: bool = True,
    mimetype: str | None = "application/epub+zip",
) -> bytes:
    """EPUB con ``chapters`` capítulos (o los ``bodies`` dados), índice NCX y metadatos."""
    contents = list(bodies) if bodies is not None else [
        chapter_body(i, paragraphs) for i in range(chapters)
    ]
    items = "".join(
        f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(len(contents))
    )
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(contents)))
    nav_points = "".join(
        f'<navPoint id="n{i}" playOrder="{i + 1}"><navLabel><text>Capítulo {i + 1}</text>'
        f'</navLabel><content src="c{i}.xhtml"/></navPoint>'
        for i in range(len(contents))
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if mimetype is not None:
            archive.writestr(zipfile.ZipInfo("mimetype"), mimetype, zipfile.ZIP_STORED)
        if include_container:
            archive.writestr("META-INF/container.xml", CONTAINER_XML)
        archive.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>"
            '<dc:identifier id="id">folio-prueba</dc:identifier><dc:language>es</dc:language>'
            '</metadata><manifest><item id="ncx" href="toc.ncx" '
            f'media-type="application/x-dtbncx+xml"/>{items}</manifest>'
            f'<spine toc="ncx">{spine}</spine></package>',
        )
        archive.writestr(
            "OEBPS/toc.ncx",
            '<?xml version="1.0" encoding="utf-8"?>'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/>'
            f"<docTitle><text>{title}</text></docTitle><navMap>{nav_points}</navMap></ncx>",
        )
        for i, body in enumerate(contents):
            archive.writestr(
                f"OEBPS/c{i}.xhtml",
                '<?xml version="1.0" encoding="utf-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>c</title></head>'
                f"<body>{body}</body></html>",
            )
        for name, data in (extra_files or {}).items():
            archive.writestr(zipfile.ZipInfo(name), data)
    return buffer.getvalue()
