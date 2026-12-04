"""Exercise the plugin over CLI and JSON-RPC on an isolated LMS 9.1.1."""
from contextlib import ExitStack
from html import unescape
from pathlib import Path
import http.client
import json
import math
import os
import re
import select
import shutil
import socket
import statistics
import struct
import subprocess
import time
import traceback
from zipfile import ZipFile
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path.home() / ".cache/yeney-test"
LMS = Path(os.environ.get("EXACTPOS_LMS", CACHE / "real-lms-9.1.1"))
LMS_VERSION = os.environ.get("EXACTPOS_LMS_VERSION", "9.1.1")
WORK = Path(os.environ["EXACTPOS_TRANSCRIPT"])
PLAYER = "02:00:00:00:15:01"
HOST = "127.0.0.1"
CLI = 19090
HTTP = 19000


def wait(check, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.002)
    raise AssertionError(f"Timed out after {timeout} seconds")


def equal(actual, expected):
    assert actual == expected, (actual, expected)


class Client:
    def __init__(self, resources):
        self.socket = resources.enter_context(socket.create_connection((HOST, CLI), timeout=3))
        self.reader = resources.enter_context(self.socket.makefile("rb"))

    def send(self, command):
        self.socket.sendall((command + "\n").encode())

    def read(self):
        return [unquote(token) for token in self.reader.readline().decode().strip().split()]

    def command(self, *words, player=PLAYER):
        prefix = [player] if player else []
        self.send(" ".join(quote(str(word), safe="+:?") for word in [*prefix, *words]))
        return self.read()

    def exact(self, player=PLAYER):
        return dict(field.split(":", 1) for field in self.command("exactposition", "?", player=player)
                    if re.match(r"^[a-z_]+:", field))


class Rpc:
    def __init__(self, resources):
        self.connection = http.client.HTTPConnection(HOST, HTTP, timeout=3)
        resources.callback(self.connection.close)

    def call(self, player, *words):
        self.connection.request(
            "POST", "/jsonrpc.js",
            json.dumps({"id": 1, "method": "slim.request", "params": [player, list(words)]}),
            {"Content-Type": "application/json"},
        )
        response = self.connection.getresponse()
        return json.loads(response.read())


class ScriptedPlayer:
    """Drive status packets at explicit times, independent of Exact Position replies."""

    def __init__(self, resources):
        self.socket = resources.enter_context(socket.create_connection((HOST, 3483), timeout=3))
        self.buffer = bytearray()
        self.tick = 100
        address = bytes.fromhex(PLAYER.replace(":", ""))
        self.send(b"HELO", struct.pack("!BB6s16sHII2s", 12, 0, address, bytes(16), 0, 0, 0, b"EN")
                  + b"Model=fixture,ModelName=Fixture,AccuratePlayPoints=1,MaxSampleRate=96000,alc,flc")

    def send(self, opcode, body):
        self.socket.sendall(opcode + struct.pack("!I", len(body)) + body)

    def stat(self, event, elapsed=0):
        self.tick += 10
        self.send(b"STAT", struct.pack("!4sBBBIIIIHIIIIHIIH", event, 0, 0, 0, 65536, 0, 0,
                                     0, 0, self.tick, 65536, 0, elapsed // 1000, 0, elapsed, 0, 0))
        return self.tick

    def stream(self, command=b"s"):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if len(self.buffer) >= 2:
                length = struct.unpack_from("!H", self.buffer)[0]
                if len(self.buffer) >= length + 2:
                    packet = bytes(self.buffer[2:length + 2])
                    del self.buffer[:length + 2]
                    if packet.startswith(b"strm" + command):
                        return packet
                    continue
            if select.select([self.socket], [], [], 0.1)[0]:
                data = self.socket.recv(65536)
                assert data, "LMS disconnected scripted player"
                self.buffer.extend(data)
        raise AssertionError(f"No strm {command!r}")


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def media():
    library = WORK / "library"
    library.mkdir()
    for name, codec, rate, length, pitch in (
        ("first.flac", "flac", 44100, 61, 331),
        ("first.m4a", "alac", 96000, 61, 431),
        ("second.m4a", "alac", 96000, 61, 581),
    ):
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"sine=frequency={pitch}:sample_rate={rate}:duration={length}",
                        "-ac", "2", "-c:a", codec, str(library / name)], check=True)
    return library


def server(resources, label, library, prepare_plugin=None, *, install_archive=False):
    base = WORK / label
    base.mkdir()
    plugins = base / "cache/InstalledPlugins/Plugins"
    native = plugins / "NativeAlac"
    native.mkdir(parents=True)
    # Seed an empty repository cache so the settings page works without Internet access.
    native_module = ""
    if install_archive:
        native_module = "<module>Plugins::NativeAlac::Plugin</module>"
        (native / "Plugin.pm").write_text(
            "package Plugins::NativeAlac::Plugin;\n"
            "use strict;\nuse warnings;\n"
            "sub initPlugin {\n"
            "    require Slim::Utils::Cache;\n"
            "    Slim::Utils::Cache->new->set(\n"
            "        'https://lms-community.github.io/lms-plugin-repository/extensions.xml_XML',\n"
            "        { plugins => [] }, 300);\n"
            "}\n1;\n"
        )
    (native / "install.xml").write_text(
        "<extension><id>native-alac-fixture</id><name>Native ALAC fixture</name><version>1.0</version>"
        f"{native_module}<defaultState>enabled</defaultState><targetApplication><id>Lyrion Music Server</id>"
        "<minVersion>9.1.1</minVersion><maxVersion>*</maxVersion></targetApplication></extension>"
    )
    (native / "custom-types.conf").write_text("alc m4a,mp4,m4b audio/x-m4a-lossless audio\n")
    (native / "custom-convert.conf").write_text("proxy alcx alc\nproxy mp4 alc\nalcx alc * *\n\t-\nmp4 alc * *\n\t-\n")
    for directory in ("prefs/plugin", "playlists", "log"):
        (base / directory).mkdir(parents=True)
    source = ROOT / "Plugins/ExactPosition"
    installed = plugins / "ExactPosition"
    if install_archive:
        # Start from the LMS state after a verified download, before restart.
        archive = base / "cache/DownloadedPlugins/ExactPosition.zip"
        archive.parent.mkdir()
        with ZipFile(archive, "w") as package:
            for path in sorted(source.rglob("*")):
                if path.is_file():
                    package.write(path, path.relative_to(source))
        (base / "prefs/plugin/state.prefs").write_text("---\n_version: 1\nExactPosition: needs-install\n")
        (base / "prefs/plugin/extensions.prefs").write_text(
            "---\n_version: 4\nplugin:\n  ExactPosition: 1\n"
        )
    else:
        shutil.copytree(source, installed)
    if prepare_plugin:
        prepare_plugin(installed / "Plugin.pm")
    (base / "prefs/server.prefs").write_text(
        f"---\naudiodir: {library}\nplaylistdir: {base / 'playlists'}\ncheckVersion: 0\n"
        "language: EN\nprioritizeNative: 1\ndisabledformats:\n"
        + "".join(f"  - {source}-{dest}-*-*\n" for source in ("alc", "alcx", "mp4")
                  for dest in ("flc", "pcm", "mp3", "aac"))
    )
    (base / "prefs/plugin/cli.prefs").write_text(f"---\ncliport: {CLI}\n_version: 1\n")
    env = dict(os.environ, PERL5LIB=os.pathsep.join([
        str(CACHE / "real-lms-perl5/lib/perl5"), os.environ.get("PERL5LIB", "")
    ]))
    output = resources.enter_context((base / "startup.log").open("w"))
    logging = "player.source=INFO"
    if install_archive:
        logging += ",server.plugins=INFO"
    process = subprocess.Popen(
        ["perl", str(LMS / "slimserver.pl"), "--prefsdir", str(base / "prefs"),
         "--cachedir", str(base / "cache"), "--logdir", str(base / "log"),
         "--httpport", str(HTTP), "--httpaddr", HOST, "--cliport", str(CLI),
         "--cliaddr", HOST, "--playeraddr", HOST, "--streamaddr", HOST,
         "--advertiseaddr", HOST, "--norestart", f"--debug={logging}"],
        stdout=output, stderr=subprocess.STDOUT, env=env,
    )
    resources.callback(terminate, process)

    def connect():
        assert process.poll() is None, (base / "startup.log").read_text()
        try:
            return Client(resources)
        except OSError:
            return None

    cli = wait(connect, 30)
    equal(cli.command("version", "?", player="")[-1], LMS_VERSION)
    cli.command("rescan", player="")
    wait(lambda: cli.command("rescan", "?", player="")[-1] == "0"
         and cli.command("info", "total", "songs", "?", player="")[-1] == "3", 45)
    return cli, base / "log/server.log"


def installed_plugin_entry(resources, log):
    base = log.parent.parent
    installed = base / "cache/InstalledPlugins/Plugins/ExactPosition"
    assert (installed / "install.xml").is_file(), "LMS did not extract the queued install"
    assert not (base / "cache/DownloadedPlugins/ExactPosition.zip").exists()

    connection = http.client.HTTPConnection(HOST, HTTP, timeout=30)
    resources.callback(connection.close)

    def fetch(path):
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.headers.get_content_type(), response.read()

    status, content_type, page = fetch("/settings/server/plugins.html")
    equal((status, content_type), (200, "text/html"))
    (WORK / "plugin-list.html").write_bytes(page)
    row = re.search(r'<li[^>]*id="plugin-ExactPosition".*?</li>', page.decode(), re.DOTALL)
    assert row, "Exact Position is missing from the LMS plugin list"
    assert "Exact Position (v0.3.0)" in row[0]
    description = re.search(r'<div class="pluginDesc">[ \t]*\n([^\r\n]+)\n[ \t]*</div>', row[0])
    assert description, "The installed plugin description must occupy one line"
    rendered = unescape(description[1].strip())
    equal(rendered, (
        "Gives other programs the exact playback position LMS holds for each player: where the current "
        "track was started (after a seek or a resume) and how far the player has played since, as two "
        "separate figures. LMS's own interface only gives their sum, which is briefly wrong after a seek. "
        "Read-only: it adds no menu, no setting and changes nothing in LMS. Originally made for YeneY "
        "(Sonos speakers as LMS players) and LampaStream (music-reactive Philips Hue lighting)."
    ))
    print(f"Installed plugin description: {rendered}")
    line = next(line.strip() for line in row[0].splitlines() if "<img src=" in line)
    print(line)
    urls = re.search(r'src="([^"]+)" srcset="([^"]+) 2x"', line)
    assert urls, line
    for size, url in zip((50, 100), urls.groups()):
        equal(url, f"/plugins/ExactPosition/html/images/icon_{size}x{size}.png")
        status, content_type, data = fetch(url)
        equal((status, content_type), (200, "image/png"))
        equal(data[:16], b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        dimensions = struct.unpack(">II", data[16:24])
        equal(dimensions, (size, size))
        (WORK / f"icon-{size}.png").write_bytes(data)
        pixels = subprocess.check_output(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "png_pipe", "-i", "pipe:0",
             "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"], input=data,
        )
        equal(pixels[3], 0)
        def pixel(x, y):
            offset = 4 * (int(size * y) * size + int(size * x))
            return pixels[offset:offset + 4]

        navy, teal = pixel(0.5, 0.5), pixel(0.42, 0.7)
        for actual, expected in ((navy, "12202e"), (teal, "46dcbe")):
            # The LMS resizer can round fully opaque alpha down by one.
            assert actual[3] >= 254, actual.hex()
            assert all(abs(a - b) <= 2 for a, b in zip(actual, bytes.fromhex(expected))), (actual.hex(), expected)
        print(f"GET {url} HTTP {status} {content_type} {size} x {size}, "
              f"navy #{navy[:3].hex()}, teal #{teal[:3].hex()}, transparent corner")
    log_lines = log.read_text().splitlines()
    extraction = next(line for line in log_lines if "extracted ExactPosition to" in line)
    print(extraction)
    startup_lines = (base / "startup.log").read_text().splitlines()
    warnings = [
        line for line in log_lines + startup_lines
        if re.search(r"ExactPosition|Exact Position|icon_(?:50|100)x|ImageResizer", line, re.I)
        and re.search(r"warn|error|fail", line, re.I)
    ]
    equal(warnings, [])
    assert not any("scheduling uninstall of ExactPosition" in line for line in log_lines)
    print("PASS LMS extracted the queued ZIP into InstalledPlugins. No icon or plugin warning/error in server.log.")


def log_since(log, mark):
    with log.open() as stream:
        stream.seek(mark)
        return stream.read()


def truth(log, mark, codec):
    evidence = log_since(log, mark)
    opening = re.findall(r"Song::open .*?seek=\w+ time=([\d.]+)", evidence)
    formats = re.findall(r"Song::open .*?streamformat=(\w+)", evidence)
    equal(len(opening), 1)
    equal(formats, [codec])
    offsets = re.findall(r"Seeking in (\d+) into", evidence)
    equal(len(offsets), 1)
    # File::open installs the target only when the file seek moves past its base offset.
    file_base = re.findall(r"duration: .*?offset: \[(\d+)\]", evidence)
    return float(opening[0]) if int(offsets[0]) > int(file_base[-1]) else 0.0


def opened(cli, player=PLAYER):
    answer = cli.exact(player)
    return answer if answer.get("opened") == "1" else None


def load(cli, library, name, player=PLAYER):
    cli.command("playlist", "play", (library / name).as_uri(), player=player)


def start(cli, scripted, library, name):
    load(cli, library, name)
    scripted.stream()
    scripted.stat(b"STMc")
    scripted.stat(b"STMs")
    wait(lambda: not any(field == "waitingToPlay:1" for field in cli.command("status", "-", "1")))


def seek(cli, scripted, log, target, codec):
    mark = log.stat().st_size
    cli.command("time", target)
    scripted.stream()
    answer = wait(lambda: opened(cli))
    expected = truth(log, mark, codec)
    # LMS's open log uses Perl's default numeric formatting. The API can
    # retain more digits than that log for an arithmetic seek target.
    equal(float(format(float(answer["start_s"]), ".15g")), expected)
    return answer, expected


def connected_reports(cli, rpc, scripted, log, library):
    def exact():
        return rpc.call(PLAYER, "exactposition", "?")["result"]

    def report():
        tick = scripted.stat(b"STMc")
        # Wait on the independently stored raw STAT point before checking STMc's value.
        answer = wait(lambda: row if (row := exact()).get("jiffies_ms") == tick else None)
        return tick, answer

    cli.command("stop")
    load(cli, library, "first.flac")
    scripted.stream()
    wait(lambda: opened(cli))
    held = exact()
    equal((held["version"], held["opened"], held["start_s"]), (2, 1, "0"))
    assert "connected_jiffies_ms" not in held, held
    print(f"Connected 1 PASS held STMc, opened={held['opened']} start_s={held['start_s']}, field absent")

    first_tick, first = report()
    equal(first.get("connected_jiffies_ms"), first_tick)
    print(f"Connected 2 PASS start_s={first['start_s']} sent={first_tick} ms "
          f"stored={first['connected_jiffies_ms']} ms")
    (WORK / "connected-answers.json").write_text(json.dumps(dict(held=held, reported=first), indent=2))
    scripted.stat(b"STMs")
    wait(lambda: cli.exact().get("waitingtoplay") == "0")

    second_held, _ = seek(cli, scripted, log, "12", "flc")
    assert "connected_jiffies_ms" not in second_held, second_held
    second_tick, second = report()
    equal((second["start_s"], second.get("connected_jiffies_ms")), ("12", second_tick))
    equal(second["track_id"], first["track_id"])
    print(f"Connected 3 PASS first start_s={first['start_s']} stored={first_tick} ms, "
          f"second start_s={second['start_s']} sent={second_tick} ms stored={second['connected_jiffies_ms']} ms")
    scripted.stat(b"STMs")
    wait(lambda: cli.exact().get("waitingtoplay") == "0")

    a, _ = seek(cli, scripted, log, "18", "flc")
    assert "connected_jiffies_ms" not in a, a
    # Hold the reply to A until the fixture has received B's start.
    b, _ = seek(cli, scripted, log, "24", "flc")
    assert "connected_jiffies_ms" not in b, b
    a_tick, late = report()
    print(f"Connected 4 observed A start_s={a['start_s']}, B start_s={b['start_s']}, "
          f"late A sent={a_tick} ms, answer start_s={late['start_s']} "
          f"stored={late.get('connected_jiffies_ms', 'absent')} ms")
    (WORK / "connected-late.json").write_text(json.dumps(late, indent=2))


def percentiles(values):
    return (min(values), statistics.median(values), sorted(values)[math.ceil(.95 * len(values)) - 1],
            max(values))


def transition(cli, scripted, log, library):
    cli.command("stop")
    cli.command("playlist", "clear")
    for name in ("first.m4a", "second.m4a"):
        cli.command("playlist", "add", (library / name).as_uri())
    equal(cli.command("playlist", "tracks", "?")[-1], "2")
    cli.command("play")
    scripted.stream()
    scripted.stat(b"STMc")
    scripted.stat(b"STMs")
    wait(lambda: cli.exact().get("waitingtoplay") == "0")

    scripted.stat(b"STMt", 600)
    wait(lambda: cli.exact().get("elapsed_ms") == "600")
    cli.command("pause", "1")
    paused = cli.exact()
    equal((paused["mode"], paused["opened"], paused["start_s"]), ("pause", "1", "0"))
    cli.command("pause", "0")
    retained = cli.exact()
    equal((retained["mode"], retained["opened"], retained["start_s"]), ("play", "1", "0"))

    cli.command("pause", "1")
    cli.command("time", "12.5")
    closed = cli.exact()
    equal((closed["mode"], closed["opened"]), ("pause", "0"))
    assert "start_s" not in closed
    mark = log.stat().st_size
    cli.command("pause", "0")
    scripted.stream()
    reopened = wait(lambda: opened(cli))
    equal(float(reopened["start_s"]), truth(log, mark, "alc"))
    equal(float(reopened["start_s"]), 12.5)
    scripted.stat(b"STMc")
    scripted.stat(b"STMs")
    wait(lambda: cli.exact().get("waitingtoplay") == "0")

    mark = log.stat().st_size
    scripted.stat(b"STMd", 600)
    scripted.stream()
    ahead = cli.exact()
    equal((ahead["index"], ahead["start_s"], ahead["streaming_index"], ahead["streaming_opened"]),
          ("0", "12.5", "1", "1"))
    equal(float(ahead["streaming_start_s"]), truth(log, mark, "alc"))
    equal(ahead["streaming_url"], (library / "second.m4a").as_uri())
    scripted.stat(b"STMc")
    scripted.stat(b"STMs")
    successor = wait(lambda: (row if (row := cli.exact()).get("index") == "1" and
                              row.get("opened") == "1" else None))
    equal(successor["start_s"], "0")
    equal(successor["track_id"], ahead["streaming_track_id"])
    assert "streaming_opened" not in successor
    (WORK / "T6.json").write_text(json.dumps(dict(paused=paused, retained=retained, closed=closed,
                                                reopened=reopened, ahead=ahead, successor=successor), indent=2))
    print("T6 PASS pause, resume, reopen, streaming ahead and natural successor")


def read_only(cli, scripted, log, library, resources, queries):
    wait(lambda: cli.command("connected", "?")[-1] == "1")
    start(cli, scripted, library, "first.flac")
    scripted.stat(b"STMt", 61000)
    wait(lambda: float(cli.command("time", "?")[-1]) == 61)
    observer = Client(resources)
    observer.send("listen 1")
    equal(observer.read(), ["listen", "1"])
    def snapshot():
        return dict(
            status=cli.command("status", "-", "2", "tags:u"),
            playlist=cli.command("playlist", "tracks", "?"),
            power=cli.command("power", "?"),
            mode=cli.command("mode", "?"),
        )

    initial = snapshot()
    before = log.stat().st_size
    for _ in range(queries):
        equal(cli.exact()["mode"], "play")
    final = snapshot()
    equal(final, initial)
    log_lines = log_since(log, before)
    # Strip log timestamps, and compare the playlist timestamp within each run.
    log_lines = re.sub(r"^\[[^\]]+\] ", "", log_lines, flags=re.MULTILINE)
    final["status"] = [field for field in final["status"]
                       if not field.startswith(("playlist_timestamp:", "player_ip:"))]
    notifications = []
    observer.send("version ?")
    while (line := observer.read()) != ["version", "9.1.1"]:
        assert line, "LMS disconnected the notification reader"
        notifications.append(line)
    return dict(observation=final, log=log_lines, notifications=notifications)



def main():
    library = media()
    failures = []

    def case(name, description, test):
        try:
            test()
        except Exception:
            failures.append(name)
            print(f"{name} FAIL {description}")
            traceback.print_exc()

    with ExitStack() as resources:
        cli, log = server(resources, "with-plugin", library, install_archive=True)
        case("Installed plugin", "description and resized pictures",
             lambda: installed_plugin_entry(resources, log))
        rpc = Rpc(resources)

        def absent():
            expected = dict(version=2, state="no_player", lms_version=LMS_VERSION,
                            plugin_version="0.3.0", tested=int(LMS_VERSION == "9.1.1"))
            equal(cli.exact(""), {key: str(value) for key, value in expected.items()})
            equal(rpc.call("", "exactposition", "?")["result"], expected)
            unknown = "02:00:00:00:15:ff"
            equal(rpc.call(unknown, "exactposition", "?")["result"]["state"], "no_player")
            equal(cli.command("exactposition", "?", player=unknown), [unknown, "exactposition", "?"])
            print("T8 missing cases PASS no player and unknown player over CLI and JSON-RPC")

        case("T8", "missing and unknown players", absent)
        scripted = ScriptedPlayer(resources)
        empty = wait(lambda: row if (row := cli.exact()).get("state") == "empty" else None)
        equal(empty["mode"], "stop")

        def t1():
            for name, codec in (("first.flac", "flc"), ("first.m4a", "alc")):
                start(cli, scripted, library, name)
                for target in ("12", "12.5", "20.25", "0.05", "0"):
                    answer, expected = seek(cli, scripted, log, target, codec)
                    print(f"  {codec} target={target} LMS_open={expected} answer={answer['start_s']}")
            print("T1 PASS five absolute seeks on native FLAC and 96 kHz native ALAC match the open log")

        def t2():
            start(cli, scripted, library, "first.m4a")
            scripted.stat(b"STMt", 753)
            wait(lambda: cli.exact().get("elapsed_ms") == "753")
            _, expected = seek(cli, scripted, log, "+12", "alc")
            assert expected >= 12.753, expected
            print(f"T2 PASS relative seek matched LMS open at {expected} s")

        def t3_t4():
            from threading import Timer
            start(cli, scripted, library, "first.m4a")
            scripted.stat(b"STMt", 500)
            wait(lambda: cli.exact().get("elapsed_ms") == "500")

            # Release the new report on a wall-clock schedule, independent of every read.
            def release():
                scripted.stat(b"STMc")
                scripted.stat(b"STMt", 0)

            timer = Timer(.75, release)
            timer.start()
            try:
                begin = time.monotonic_ns()
                answer, expected = seek(cli, scripted, log, "12", "alc")
                equal((expected, answer["elapsed_ms"], answer["waitingtoplay"]), (12.0, "500", "1"))
                equal(float(answer["time_s"]), 12.5)
                equal(float(cli.command("time", "?")[-1]), 12.5)
                measured = (time.monotonic_ns() - begin) / 1e6
                print(f"T4 PASS held new STAT 750 ms, old elapsed 500 ms, LMS time 12.5 s, "
                      f"open log and plugin 12 s at {measured:.3f} ms")
            finally:
                timer.join()
            wait(lambda: cli.exact().get("elapsed_ms") == "0")
            scripted.stat(b"STMt", 500)
            wait(lambda: cli.exact().get("elapsed_ms") == "500")
            answer, expected = seek(cli, scripted, log, "60.95", "alc")
            equal((float(answer["start_s"]), float(answer["time_s"]), float(answer["duration_s"])),
                  (60.95, 61.0, 61.0))
            equal(float(cli.command("time", "?")[-1]), 61.0)
            (WORK / "answer.json").write_text(json.dumps(rpc.call(PLAYER, "exactposition", "?")["result"], indent=2))
            print("T3 PASS start 60.95 s, LMS time capped at duration 61 s")

        def t8_loaded():
            start(cli, scripted, library, "first.flac")
            cli.command("pause", "1")
            equal(cli.exact()["mode"], "pause")
            cli.command("stop")
            answer = cli.exact()
            equal((answer["state"], answer["mode"], answer["opened"]), ("stopped", "stop", "0"))
            assert "start_s" not in answer
            print("T8 loaded cases PASS empty, paused and stopped")

        def t9():
            start(cli, scripted, library, "first.flac")
            values = []
            for _ in range(1000):
                begin = time.monotonic_ns()
                cli.exact()
                values.append((time.monotonic_ns() - begin) / 1e6)
            _, median, p95, maximum = percentiles(values)
            (WORK / "T9.json").write_text(json.dumps(values))
            print(f"T9 PASS 1000 CLI round trips, median/p95/max {median:.3f}/{p95:.3f}/{maximum:.3f} ms")

        case("Connected", "connected report clock and late report",
             lambda: connected_reports(cli, rpc, scripted, log, library))
        case("T1", "absolute seeks", t1)
        case("T2", "relative seek", t2)
        case("T3/T4", "clamp and contamination", t3_t4)
        case("T6", "pause, resume and successor", lambda: transition(cli, scripted, log, library))
        case("T8", "empty, paused and stopped", t8_loaded)
        case("T9", "query costs", t9)

    with ExitStack() as resources:
        cli, log = server(resources, "query-comparison", library)
        scripted = ScriptedPlayer(resources)
        observed = read_only(cli, scripted, log, library, resources, 200)
    with ExitStack() as resources:
        cli, log = server(resources, "control-queries", library)
        scripted = ScriptedPlayer(resources)
        control = read_only(cli, scripted, log, library, resources, 0)
    (WORK / "T7.json").write_text(json.dumps(dict(observed=observed, control=control), indent=2))

    def t7():
        assert not any("exactposition" in " ".join(line) for line in observed["notifications"])
        equal(observed, control)
        print("T7 PASS 200 queries leave playback status, playlist, power, mode, log and notifications equal")

    case("T7", "read-only comparison", t7)
    if failures:
        print("Failed cases:", ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
