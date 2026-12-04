"""Repeat the STARTPOS-01 direct bridge trials with Exact Position in the LMS cache."""
from contextlib import ExitStack
from itertools import cycle
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time
import types

from integration import Client, LMS, LMS_VERSION, ROOT, WORK, equal, percentiles, truth

BRIDGE = Path(os.environ["EXACTPOS_BRIDGE"])
FIXTURE = BRIDGE / "tests/real_lms_test.py"


def measure(fixture):
    cli, player, base, speaker, rows, wait = (
        fixture[key] for key in ("cli", "mac", "base", "sonos", "window_ids", "wait")
    )
    bridge_log = base / "bridge.log"
    lms_log = base / "log/server.log"
    samples = []
    with ExitStack() as stack, (WORK / "T5.jsonl").open("w") as records:
        reader = Client(stack)
        for trial, delay in zip(range(1, 97), cycle((0, 1, 3, 6))):
            with bridge_log.open() as stream:
                stream.seek(0, 2)
                cli("playlistcontrol cmd:load track_id:" + ",".join(rows), player)
                fixture["select_item"](0)
                starts = 0
                sealed = False
                deadline = time.monotonic() + 14
                while time.monotonic() < deadline:
                    line = stream.readline()
                    if not line:
                        time.sleep(.0005)
                        continue
                    starts += "queue command strm s" in line
                    sealed |= "queue row complete" in line
                    if sealed and starts >= 2:
                        break
                else:
                    raise AssertionError(f"Trial {trial}: no natural successor")
            if delay:
                time.sleep(delay / 1000)
            mark = lms_log.stat().st_size
            commands = len(speaker.requests)
            start = time.monotonic_ns()
            reader.send(f"{player} time 12")
            reader.read()

            first = None
            checks = []
            while time.monotonic_ns() - start < 180_000_000:
                answer = reader.exact(player)
                latency = (time.monotonic_ns() - start) / 1e6
                status = reader.command("status", "-", "1", player=player)
                if answer.get("opened") == "1":
                    first = latency if first is None else first
                    equal(float(answer["start_s"]), 12.0)
                checks.append({"ms": latency, "position": answer, "status": status})
                time.sleep(.002)
            assert first is not None, trial
            equal(truth(lms_log, mark, "alc"), 12.0)
            wait(lambda: any(action[0] == "Seek" for action in speaker.requests[commands:]),
                 6, "speaker fixture seek")
            samples.append(first)
            records.write(json.dumps(dict(trial=trial, delay_ms=delay, first_ms=first, checks=checks)) + "\n")
            records.flush()
            cli("stop", player)
            wait(lambda: not fixture["items"](), 10, "queue released")
    low, middle, _, high = percentiles(samples)
    print(f"T5 PASS 96/96 unheld STARTPOS-01 successor seeks, first opened min/median/max "
          f"{low:.3f}/{middle:.3f}/{high:.3f} ms")


def install_plugin(base):
    shutil.copytree(ROOT / "Plugins/ExactPosition", base / "cache/InstalledPlugins/Plugins/ExactPosition")


def replace_once(source, old, new):
    equal(source.count(old), 1)
    return source.replace(old, new)


def main():
    cache = WORK / "bridge-fixture"
    cache.mkdir()
    perl = Path.home() / ".cache/yeney-test/real-lms-perl5"
    os.environ.update(
        YENEY_TEST_CACHE=str(cache),
        YENEY_REAL_LMS_HOME=str(LMS),
        YENEY_REAL_LMS_PERL5=str(perl),
        YENEY_ACCEPTANCE_BINARY=str(BRIDGE / "yeney"),
        YENEY_QUEUE_PACING="off",
        YENEY_FAKE_WEBSOCKET="1",
        YENEY_POSITION_SOURCE="websocket",
        YENEY_REAL_LMS_NAV_INVARIANTS="1",
        YENEY_NAV_CASE="S4",
        YENEY_NAV_MEDIA="converted",
    )
    assert (LMS / "slimserver.pl").is_file(), LMS
    subprocess.run(["perl", "-MIO::Socket::SSL", "-MNet::SSLeay", "-e", "1"],
                   env=dict(os.environ, PERL5LIB=str(perl / "lib/perl5")), check=True)
    source = FIXTURE.read_text()
    source = replace_once(source, "cli('version ?')[-1]=='9.1.1'",
                          f"cli('version ?')[-1]=={LMS_VERSION!r}")
    source = replace_once(source, "    tap=Tap()\n", "")
    source = source.replace("f'--server=127.0.0.1:{tap.port}'", "'--server=127.0.0.1:3483'")
    source = replace_once(source, "install()\nperl_env", "install()\ninstall_plugin(base)\nperl_env")
    begin = source.index("    wait(lambda:any(r['op']=='HELO'")
    end = source.index("    if nav_media:", begin)
    source = source[:begin] + """    identities = []
    def direct_identity():
        identities[:] = [field[9:] for field in cli('players 0 10') if field.startswith('playerid:')]
        return len(identities) == 1
    wait(direct_identity, 10, 'direct player registration')
    mac = identities[0]
    wait(lambda: cli('connected ?', mac)[-1] == '1', 10, 'direct player connected')
""" + source[end:]
    begin = source.index("    if nav_media:\n        def native_alac_wire")
    end = source.index("    (base/'owner-cli.json')", begin)
    source = source[:begin] + source[end:]
    nav = types.ModuleType("navigation_invariants_real_lms")
    nav.run = measure
    sys.modules[nav.__name__] = nav
    sys.path.insert(0, str(FIXTURE.parent))
    exec(compile(source, str(FIXTURE), "exec"), {
        "__file__": str(FIXTURE), "__name__": "__main__", "install_plugin": install_plugin,
    })


if __name__ == "__main__":
    main()
