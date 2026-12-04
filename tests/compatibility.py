"""Inject missing members in an isolated LMS and verify native playback keeps working."""
from contextlib import ExitStack
import json

from integration import LMS_VERSION, PLAYER, ROOT, WORK, Rpc, ScriptedPlayer, equal, log_since, media, server, start, truth, wait

DEPENDENCIES = {
    "Slim::Control::Request": "client",
    "Slim::Player::Client": "controller id isPlaying streamStartTimestamp",
    "Slim::Player::Player": "isPlayer",
    "Slim::Player::StreamingController": "playingSong streamingSong songStreamController master isPaused isStopped",
    "Slim::Player::Song": "status startOffset duration index track "
                         "STATUS_READY STATUS_STREAMING STATUS_PLAYING STATUS_FAILED STATUS_FINISHED",
    "Slim::Player::SongStreamController": "song",
    "Slim::Player::Squeezebox2": "songElapsedSeconds",
    "Slim::Schema::Track": "id url",
    "Slim::Player::Source": "playmode songTime",
    "Slim::Networking::Slimproto": "status heartbeat",
}


def prepare_plugin(plugin, startup=None):
    with plugin.open("a") as copy:
        copy.write((ROOT / "tests/faults.pm").read_text())
    if startup:
        (plugin.parent / "startup-fault").write_text(startup + "\n")


def expected(version=LMS_VERSION):
    return dict(version=2, lms_version=version, plugin_version="0.3.1", tested=int(version == "9.1.1"))


def exact(rpc):
    return rpc.call(PLAYER, "exactposition", "?")["result"]


def unsupported(rpc, missing, version=LMS_VERSION):
    answer = exact(rpc)
    equal(answer, dict(expected(version), state="unsupported", missing=missing))
    equal(exact(rpc), answer)
    return answer


def check_playback(cli, scripted, log, seek_to):
    equal(cli.command("connected", "?")[-1], "1")
    mark = log.stat().st_size
    cli.command("time", str(seek_to))
    scripted.stream()
    scripted.stat(b"STMc")
    scripted.stat(b"STMs")
    scripted.stat(b"STMt", 250)
    wait(lambda: "waitingToPlay:1" not in cli.command("status", "-", "1"))
    time_s = wait(lambda: value if (value := float(cli.command("time", "?")[-1])) >= seek_to + .20 else None)
    equal(truth(log, mark, "flc"), seek_to)
    return {"mode": cli.command("mode", "?")[-1], "time_s": time_s, "open_s": seek_to,
            "connected": cli.command("connected", "?")[-1]}


def plugin_log(log, mark):
    return [line for line in log_since(log, mark).splitlines()
            if "Exact Position unsupported:" in line]


def main():
    library = media()
    with (WORK / "faults.jsonl").open("w") as evidence:
        def record(name, answer, lines, playback):
            evidence.write(json.dumps(dict(dependency=name, answer=answer, log=lines, playback=playback)) + "\n")
            evidence.flush()
            print(f"Compatibility PASS {name}: {answer['state']}; log lines={len(lines)}; "
                  f"native seek opened at {playback['open_s']} s; LMS time {playback['time_s']:.3f} s ({playback['mode']})", flush=True)

        with ExitStack() as resources:
            cli, log = server(resources, "runtime", library, prepare_plugin)
            rpc = Rpc(resources)
            scripted = ScriptedPlayer(resources)
            wait(lambda: cli.command("connected", "?")[-1] == "1")
            start(cli, scripted, library, "first.flac")
            scripted.stat(b"STMt", 500)
            wait(lambda: exact(rpc).get("elapsed_ms") == 500)
            fault = log.parent.parent / "cache/InstalledPlugins/Plugins/ExactPosition/query-fault"
            mark = log.stat().st_size
            cases = [(f"{package}::{member}", f"{package}::{member}")
                     for package, members in DEPENDENCIES.items() for member in members.split()]
            cases.extend((f"status:{field}", f"Slim::Networking::Slimproto::status.{field}")
                         for field in ("jiffies", "elapsed_milliseconds"))
            cases.extend([("mode:warning", "Slim::Player::Source::playmode"),
                          ("offset:malformed", "Slim::Player::Song::startOffset"),
                          ("connected:malformed", "Slim::Player::Client::streamStartTimestamp")])
            for index, (injection, missing) in enumerate(cases):
                fault.write_text(injection + "\n")
                answer = unsupported(rpc, missing)
                playback = check_playback(cli, scripted, log, 10 + index % 20)
                equal(playback["mode"], "play")
                lines = plugin_log(log, mark)
                equal(len(lines), int(index == 0))
                record(injection, answer, lines, playback)
                mark = log.stat().st_size
                fault.unlink()
                equal(exact(rpc)["state"], "loaded")
                wait(lambda: "elapsed_ms" in exact(rpc))
            for logfile in (log, log.parent.parent / "startup.log"):
                assert "fixture warning" not in logfile.read_text()

        startup_cases = [
            ("missing-version", "main::VERSION", "unknown"),
            ("missing-offset", "Slim::Player::Song::startOffset", LMS_VERSION),
            ("missing-connected", "Slim::Player::Client::streamStartTimestamp", LMS_VERSION),
            ("new-version", "version:10.0.0", "10.0.0"),
        ]
        for label, injection, version in startup_cases:
            with ExitStack() as resources:
                cli, log = server(resources, label, library, lambda plugin: prepare_plugin(plugin, injection))
                rpc = Rpc(resources)
                scripted = ScriptedPlayer(resources)
                wait(lambda: cli.command("connected", "?")[-1] == "1")
                start(cli, scripted, library, "first.flac")
                if label != "new-version":
                    answer = unsupported(rpc, injection, version)
                else:
                    answer = exact(rpc)
                    equal({field: answer[field] for field in expected(version)}, expected(version))
                    equal((answer["state"], answer["opened"], answer["start_s"]), ("loaded", 1, "0"))
                playback = check_playback(cli, scripted, log, 12)
                lines = plugin_log(log, 0)
                equal(len(lines), int(label != "new-version"))
                record(f"startup:{injection}", answer, lines, playback)


if __name__ == "__main__":
    main()
