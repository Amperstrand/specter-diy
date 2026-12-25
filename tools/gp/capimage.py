#!/usr/bin/env python3
"""Turn a CAP file (a ZIP, usually named .cap or .jar) into a load image.

The image is what an INSTALL [for load] + LOAD sends: the CAP
components concatenated in load-file order, each with its own tag and
size header, without the Debug and Descriptor components (which are
not loaded). That is the same byte string GlobalPlatformPro loads
(CAPFile.getCode()).

    python3 tools/gp/capimage.py applet.cap applet.capimage
    python3 tools/gp/capimage.py applet.cap --print

Prints the package AID, the applet AIDs read from the Header and
Applet components, the length and the SHA-256 of the image.
"""
import hashlib
import io
import sys
import zipfile

# Component order of the load file: the order the reference tool
# sends (GlobalPlatformPro / pro.javacard.capfile, CAPFile.componentNames),
# which is not the order the entries have in the ZIP. The image this
# tool writes is byte-identical to the reference's CAPFile.getCode().
ORDER = ["Header", "Directory", "Import", "Applet", "Class", "Method",
         "StaticField", "Export", "ConstantPool", "RefLocation", "Descriptor", "Debug"]
NOT_LOADED = ("Descriptor", "Debug")
MAGIC = (b"\xde\xca\xff\xc0", b"\xde\xca\xff\xed")


def read_image(data):
    """Image bytes from a ZIP, or from an image given as is."""
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = {}
            for name in archive.namelist():
                base = name.rsplit("/", 1)[-1]
                if name.endswith(".cap") and base[:-4] in ORDER:
                    parts[base[:-4]] = archive.read(name)
            missing = [c for c in ("Header", "Directory", "Method") if c not in parts]
            if missing:
                raise ValueError("not a CAP file: no %s component" % ", ".join(missing))
            return b"".join(parts[c] for c in ORDER if c in parts and c not in NOT_LOADED)
    if data[:1] == b"\x01" and data[3:7] in MAGIC:
        return data
    raise ValueError("not a CAP file: neither a ZIP of components nor a load image")


def components(image):
    """Yield (tag, body) for each component of an image."""
    pos = 0
    while pos < len(image):
        if pos + 3 > len(image):
            raise ValueError("truncated component header at %d" % pos)
        tag = image[pos]
        size = int.from_bytes(image[pos + 1:pos + 3], "big")
        body = image[pos + 3:pos + 3 + size]
        if len(body) != size:
            raise ValueError("component %d runs past the end" % tag)
        yield tag, body
        pos += 3 + size


def describe(image):
    """(package AID, [applet AIDs], major, minor) from an image.

    Header component body, as the reference reads it: magic (4) | CAP
    minor | CAP major | flags | package version minor | package
    version major | package AID length | package AID.
    """
    package, applets, version = None, [], None
    for tag, body in components(image):
        if tag == 1 and package is None:
            if body[:4] not in MAGIC:
                raise ValueError("not a load image: Header magic is %s" % body[:4].hex())
            version = (body[5], body[4])
            package = body[10:10 + body[9]]
        elif tag == 3:
            i = 1
            for _ in range(body[0]):
                applets.append(body[i + 1:i + 1 + body[i]])
                i += 1 + body[i] + 2
    if package is None or len(package) < 5:
        raise ValueError("not a load image: no Header component with a package AID")
    return package, applets, version[0], version[1]


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) < 1 or "--help" in argv:
        print(__doc__.strip())
        return 2
    with open(args[0], "rb") as f:
        data = f.read()
    image = read_image(data)
    package, applets, major, minor = describe(image)
    print("package AID:  %s" % package.hex().upper())
    for aid in applets:
        print("applet AID:   %s" % aid.hex().upper())
    print("CAP version:  %d.%d" % (major, minor))
    print("length:       %d bytes" % len(image))
    print("sha256:       %s" % hashlib.sha256(image).hexdigest())
    if len(args) > 1:
        with open(args[1], "wb") as f:
            f.write(image)
        print("written:      %s" % args[1])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
