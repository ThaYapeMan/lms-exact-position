#!/usr/bin/env python3
"""Build the versioned LMS archive and its repository manifest."""
from hashlib import sha1
from io import BytesIO
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Plugins/ExactPosition"
PROJECT = "https://github.com/ThaYapeMan/lms-exact-position"
RAW = "https://raw.githubusercontent.com/ThaYapeMan/lms-exact-position/main/"


def translations(files, token):
    if "strings.txt" not in files:  # Previous releases used literal text.
        return {"EN": token}
    entries = files["strings.txt"].decode().strip().split("\n\n")
    for entry in entries:
        key, *lines = entry.splitlines()
        if key == token:
            return dict(line.split(None, 1) for line in lines)
    raise ValueError(f"Missing translation for {token}")


def release(files):
    metadata = ET.fromstring(files["install.xml"])
    version = metadata.findtext("version")
    filename = f"dist/ExactPosition-{version}.zip"
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(files.items()):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED, compresslevel=9)
    package = buffer.getvalue()

    extensions = ET.Element("extensions")
    details = ET.SubElement(extensions, "details")

    plugins = ET.SubElement(extensions, "plugins")
    plugin = ET.SubElement(plugins, "plugin", name="ExactPosition", version=version,
                           minTarget=metadata.findtext("targetApplication/minVersion"),
                           maxTarget=metadata.findtext("targetApplication/maxVersion"))
    for lang, name in translations(files, metadata.findtext("name")).items():
        ET.SubElement(details, "title", lang=lang).text = name
        ET.SubElement(plugin, "title", lang=lang).text = name
    for lang, description in translations(files, metadata.findtext("description")).items():
        ET.SubElement(plugin, "desc", lang=lang).text = description
    ET.SubElement(plugin, "changes", lang="EN").text = "Follows the coding style of LMS's own plugins; no change in behaviour."
    ET.SubElement(plugin, "creator").text = metadata.findtext("creator")
    ET.SubElement(plugin, "category").text = "tools"
    ET.SubElement(plugin, "link").text = PROJECT
    ET.SubElement(plugin, "icon").text = RAW + "Plugins/ExactPosition/HTML/EN/" + metadata.findtext("icon")
    ET.SubElement(plugin, "url").text = RAW + filename
    ET.SubElement(plugin, "sha").text = sha1(package).hexdigest()
    ET.indent(extensions, space="  ")
    manifest = ET.tostring(extensions, encoding="utf-8", xml_declaration=True) + b"\n"
    return {filename: package, "repo.xml": manifest}


def sources():
    return {path.relative_to(SOURCE).as_posix(): path.read_bytes()
            for path in SOURCE.rglob("*") if path.is_file()}


if __name__ == "__main__":
    for name, content in release(sources()).items():
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
