"""Install and update Exact Position through the LMS Plugins settings page."""
from contextlib import ExitStack
from hashlib import sha1
from html import unescape
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sys
from threading import Thread
from urllib.parse import urlencode, urlsplit
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from integration import (HOST, HTTP, LMS_VERSION, WORK, Rpc, equal, installed_plugin_entry,
                         media, server, start_server)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_release import PROJECT, RAW, ROOT, release, sources, translations


PAGE = "/settings/server/plugins.html"
DESCRIPTION = translations(sources(), "PLUGIN_EXACTPOSITION_DESC")["EN"]


def check_release(files):
    products = release(files)
    for name, content in products.items():
        equal((ROOT / name).read_bytes() == content, True)
    manifest = ET.fromstring(products["repo.xml"]).find("plugins/plugin")
    package = products[manifest.findtext("url").removeprefix(RAW)]
    equal(manifest.findtext("sha"), sha1(package).hexdigest())
    install = ET.fromstring(files["install.xml"])
    for attribute, path in (("version", "version"), ("minTarget", "targetApplication/minVersion"),
                            ("maxTarget", "targetApplication/maxVersion")):
        equal(manifest.get(attribute), install.findtext(path))
    for tag, key in (("title", "name"), ("desc", "description")):
        texts = {item.get("lang"): item.text for item in manifest.findall(tag)}
        equal(set(texts), {"EN", "NL"})
        equal(texts, translations(files, install.findtext(key)))
    equal(manifest.findtext("link"), install.findtext("homepageURL"))
    equal(manifest.findtext("link"), PROJECT)
    print(f"PASS committed repository and ZIP match the release builder; SHA-1 {sha1(package).hexdigest()}")
    return products


def local_repository(resources, products, files):
    requests = []
    icon = ET.fromstring(files["install.xml"]).findtext("icon")
    documents = {"/" + name: content for name, content in products.items()}
    documents["/Plugins/ExactPosition/HTML/EN/" + icon] = files["HTML/EN/" + icon]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(path)
            if path not in documents:
                self.send_error(404)
                return
            content = documents[path]
            if path == "/repo.xml":
                content = content.replace(RAW.encode(), address.encode())
            self.send_response(200)
            extension = path.rsplit(".", 1)[-1]
            self.send_header("Content-Type", {"zip": "application/zip", "xml": "text/xml",
                                              "png": "image/png"}[extension])
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    listener = resources.enter_context(ThreadingHTTPServer((HOST, 0), Handler))
    address = f"http://{HOST}:{listener.server_port}/"
    worker = Thread(target=listener.serve_forever)
    worker.start()
    resources.callback(worker.join)
    resources.callback(listener.shutdown)
    return address + "repo.xml", requests


def fetch(resources, path, **form):
    connection = HTTPConnection(HOST, HTTP, timeout=45)
    resources.callback(connection.close)
    if form:
        connection.request("POST", path, urlencode(form),
                           {"Content-Type": "application/x-www-form-urlencoded"})
    else:
        connection.request("GET", path)
    response = connection.getresponse()
    content_type = response.headers.get_content_type()
    body = response.read()
    equal(response.status, 200)
    return content_type, body


def page(resources, name, **form):
    _, body = fetch(resources, PAGE, **form)
    (WORK / f"{name}.html").write_bytes(body)
    return body.decode()


def save(resources, name, html, address, **fields):
    nonce = re.search(r'name="rand" type="hidden" value="([^"]+)"', html)[1]
    return page(resources, name, saveSettings=1, rand=nonce, repos=address, **fields)


def row(html, key, version):
    match = re.search(rf'<li[^>]*id="plugin-{key}".*?</li>', html, re.DOTALL)
    assert match, f"Missing LMS listing {key} {version}"
    assert f"Exact Position (v{version})" in match[0]
    return match[0]


def check_query(resources, cli, version):
    expected = dict(version="2", lms_version=LMS_VERSION, plugin_version=version,
                    tested=str(int(LMS_VERSION == "9.1.1")),
                    state="no_player")
    equal(cli.exact(""), expected)
    print(" ".join(cli.command("exactposition", "?", player="")))
    result = Rpc(resources).call("", "exactposition", "?")
    equal({key: str(value) for key, value in result["result"].items()}, expected)
    print(result["result"])


def install(resources, library, address, version, *, local=False):
    with ExitStack() as running:
        _, log = server(running, "repository-lms", library, repository_install=True)
        before = page(running, "settings-before")
        assert "SETUP_PLUGINS" in before
        _, settings = fetch(running, "/settings/index.html")
        (WORK / "settings-index.html").write_bytes(settings)
        assert b"<title>Server Settings</title>" in settings
        assert b"title: 'Manage Plugins'" in settings
        assert b'''SqueezeJS.Strings['apply'] = "Apply";''' in settings
        assert "Additional Repositories" in before
        print("LMS Server Settings → Manage Plugins → Additional Repositories")
        available = save(running, "settings-repository", before, address)
        listing = row(available, "ExactPosition", version)
        description = DESCRIPTION
        if version == "0.3.3":
            with ZipFile(ROOT / "dist/ExactPosition-0.3.3.zip") as archive:
                description = ET.fromstring(archive.read("install.xml")).findtext("description")
        assert description in unescape(listing)
        link = re.search(r'<a href="([^"]+)" target="plugin_desc">More Info</a>', listing)
        assert link, listing
        equal(unescape(link[1]), PROJECT)
        icon = unescape(re.search(r'<img src="([^"]+)"', listing)[1])
        assert "/imageproxy/" in icon and "icon.png" in icon
        if local:
            path = urlsplit(icon)
            content_type, image = fetch(running, path.path + ("?" + path.query if path.query else ""))
            equal(content_type, "image/png")
            assert image.startswith(b"\x89PNG\r\n\x1a\n")
        print(f"PASS LMS offered Exact Position v{version} with the approved description and picture")
        save(running, "settings-install", available, address,
             **{"ExactPosition": "Exact Position", "install:ExactPosition": ""})
        base = log.parent.parent
        assert (base / "cache/DownloadedPlugins/ExactPosition.zip").is_file()
    cli, log = start_server(resources, base)
    check_query(resources, cli, version)
    return base, log


def main():
    files = sources()
    products = check_release(files)
    library = media()
    if sys.argv[1:] == ["--public"]:
        with ExitStack() as resources:
            _, log = install(resources, library, RAW + "repo.xml", "0.4.0")
            installed_plugin_entry(resources, log)
        return

    # Exercise the update with the archive shipped to existing installations.
    previous_zip = "dist/ExactPosition-0.3.3.zip"
    with ZipFile(ROOT / previous_zip) as archive:
        older = {name: archive.read(name) for name in archive.namelist()}
    previous = release(older)
    equal(previous[previous_zip], (ROOT / previous_zip).read_bytes())
    with ExitStack() as repositories:
        current_url, current_gets = local_repository(repositories, products, files)
        with ExitStack() as running:
            base, log = install(running, library, current_url, "0.4.0", local=True)
            installed_plugin_entry(running, log)
        assert "/dist/ExactPosition-0.4.0.zip" in current_gets
        base.rename(WORK / "fresh-install-lms")
        old_url, old_gets = local_repository(repositories, previous, older)
        with ExitStack() as running:
            base, _ = install(running, library, old_url, "0.3.3", local=True)
            before = page(running, "settings-before-update")
            available = save(running, "settings-update-offer", before, current_url)
            row(available, "update:ExactPosition", "0.4.0")
            print("PASS LMS offered the update from 0.3.3 to 0.4.0")
            save(running, "settings-update", available, current_url, **{"update:ExactPosition": "Exact Position"})
            assert (base / "cache/DownloadedPlugins/ExactPosition.zip").is_file()
        assert "/dist/ExactPosition-0.3.3.zip" in old_gets
        equal(current_gets.count("/dist/ExactPosition-0.4.0.zip"), 2)
        with ExitStack() as running:
            cli, log = start_server(running, base)
            check_query(running, cli, "0.4.0")
            installed_plugin_entry(running, log)
            print("PASS LMS installed the offered update and answered after restart")
            active = page(running, "settings-before-remove")
            save(running, "settings-remove", active, current_url, **{"install:ExactPosition": ""})
        with ExitStack() as running:
            cli, _ = start_server(running, base)
            assert not (base / "cache/InstalledPlugins/Plugins/ExactPosition").exists()
            equal(cli.exact(""), {})
        print("PASS LMS removed Exact Position after clearing its checkbox and restarting")


if __name__ == "__main__":
    main()
