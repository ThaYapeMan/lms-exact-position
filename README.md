<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/yeney-dark.svg">
  <img src="docs/yeney-light.svg" alt="" width="32" height="32">
</picture>
Exact Position
</h1>

Exact Position reports where LMS started the current track for each player. After a seek, LMS can briefly add elapsed time from the previous stream to the new start offset. The plugin reads the offset directly without changing playback.

Version 0.4.0 is a plain rewrite that removes six fields unused by known clients, `elapsed_ms`, `jiffies_ms`, `received_s`, `time_s`, `duration_s` and `waitingtoplay`.

## Who it is for

If you use [YeneY](https://github.com/ThaYapeMan/YeneY) with your Sonos speakers,
install Exact Position and you're done. LampaStream does not use it yet.
If you're writing a program that needs the playback position, see [Query](#query).

## Installing

1. Open LMS **Settings**, go to **Manage Plugins** and find **Additional
   Repositories**. Paste this address into an empty box and click **Apply**.

   ```text
   https://raw.githubusercontent.com/ThaYapeMan/lms-exact-position/main/repo.xml
   ```

2. Tick **Exact Position** in the list and click **Apply**. Accept the
   third-party plugin prompt and restart LMS when prompted.

To check the installation, send `exactposition ?` over the LMS command-line
interface. Here is the reply from LMS 9.1.1 when no player is specified.

```text
exactposition lms_version:9.1.1 plugin_version:0.4.0 state:no_player tested:1 version:2
```

LMS offers new versions under **Manage Plugins**. Apply the update and restart
LMS. To remove the plugin, untick **Exact Position**, click **Apply** and
restart LMS.

## Installing by hand

On LMS 9.1.1 installed from the Debian package, place the folder
`Plugins/ExactPosition` at `/usr/share/squeezeboxserver/Plugins/ExactPosition`
and restart the `lyrionmusicserver` service. Keep just one copy installed so
LMS has a single copy to load.

## Query

Use the start offset and connected report to match a seek to a playback run.

On the LMS CLI, send `<playerid> exactposition ?`. On JSON-RPC, call `slim.request` with `["<playerid>", ["exactposition", "?"]]` as its parameters. CLI values are URL-escaped `key:value` tokens. JSON-RPC returns the fields in `result`. Optional fields are omitted when unavailable.

| Field | Meaning |
| --- | --- |
| `version` | Response format version, integer `2`. Format 2 adds `connected_jiffies_ms` to format 1. |
| `lms_version` | The running LMS version. |
| `plugin_version` | Exact Position version, currently `0.4.0`. |
| `tested` | `1` for an LMS version that passed the suite (currently 9.1.1), otherwise `0`. |
| `state` | `no_player`, `empty` (no song in the controller queue), `stopped` (a retained song in stop mode), `loaded`, or `unsupported`. |
| `missing` | A short error message if the playback query failed. Present for `unsupported` only. |
| `mode` | LMS status mode, `play`, `pause` or `stop`. |
| `opened` | `1` when LMS shows an opened playing run, otherwise `0`. Present when there is a playing song object. |
| `start_s` | That song's LMS start offset in seconds, as decimal text, with no plugin rounding or duration cap. Present only when `opened=1`. |
| `connected_jiffies_ms` | Player clock reading in milliseconds from the connected report LMS has stored for its latest start sent to this player. Absent while LMS has no connected report for that start. |
| `index` | Zero-based LMS playlist index of the playing song. |
| `track_id` | LMS database ID for the playlist track, when available. |
| `url` | LMS URL of the playlist track. |
| `streaming_opened`, `streaming_start_s`, `streaming_index`, `streaming_track_id`, `streaming_url` | The corresponding fields when the streaming and playing song objects differ. |

With no player, the answer contains the four version and test fields and `state=no_player`. JSON-RPC gives this same answer for an unknown player. For an unknown player on the native CLI, LMS echoes the command before plugin dispatch. LMS may log its built-in unknown-command warning if CLI warning logging is enabled. An empty player has a mode and no song fields. A stopped player can still have song metadata.

If the playback query dies, the plugin returns the four version and test fields, `state=unsupported` and `missing`. It logs the first failure once per LMS start and retries on each query.

LMS 9.1.1 and later can load the plugin. On an untested version, the plugin answers with `tested=0`. Callers decide whether to accept the result. Run the suite when upgrading LMS to check for changes in behavior.

### Opened runs

`opened` describes the playing run at query time. T6 observes three states.

- **Open.** `opened=1` and `start_s` is present. Pausing and resuming can retain that open run and its offset.
- **Closed during a reopen.** When LMS closes the stream after a seek during pause, `opened=0` and `start_s` is omitted.
- **Open again.** Once LMS reopens the song on resume, `opened=1` and `start_s` is the offset of the reopened run.

The song fields `index`, `track_id` and `url` name the song. For an opened run, read `connected_jiffies_ms` together with those fields and `start_s`. The clock reading belongs to the addressed player. If LMS starts streaming the next song ahead of playback, the stored reading follows that latest start while the playing fields can still describe the earlier song.

On the same track, the clock reading identifies the start except when two starts are closer together than the time a connected report takes to arrive. In that case LMS can pair the earlier start's clock reading with the later start's offset.

## LMS behavior

In LMS 9.1.1, `Song::open` installs the start offset and marks the song as streaming after creating a stream controller. `StreamingController::_Stream` installs that controller once the player's stream start succeeds. Exact Position checks the song's status and controller ownership together for a streaming song. While a controller is installed, a song LMS has moved into playing or finished status can retain its start offset while a different song is streaming ahead.

The stream controller's Perl reference identifies that object during its lifetime. LMS drops it on close or when another song opens, and Perl can reuse its address. LMS also reuses song objects for some seeks. These objects cannot serve as persistent or unique opened-run identifiers.

The handler reads LMS playback and playlist state. When a query names a player, LMS itself updates that player's last activity timestamp in its CLI and JSON-RPC dispatchers. LMS can log the request itself if protocol logging is enabled.

## Tests and licence

The integration suite uses the cached Linux distribution of **LMS 9.1.1**. Only this version has passed the full suite. Run `tests/run` from the checkout. It requires Python 3, Perl and the cached LMS dependencies, FFmpeg, a YeneY checkout with the Exact Position test fixture hooks, its corresponding built binary and test dependencies, and Linux network namespace tooling with passwordless sudo. To test another LMS release, point `EXACTPOS_LMS` to its unpacked local distribution, set `EXACTPOS_LMS_VERSION` to its version string, and run `tests/run` with that release’s Perl dependencies available. Set `EXACTPOS_BRIDGE` to select the bridge checkout. The suite uses a loopback-only namespace and generates its media in the transcript directory.

Exact Position, a plugin for Lyrion Music Server
Copyright (C) 2026 Jaap van Vliet

This program is free software; you can redistribute it and/or modify it under the terms of
version 2 of the GNU General Public License as published by the Free Software Foundation.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
General Public License for more details.

See `LICENSE` for the full licence text.

The YeneY mark and name identify Jaap van Vliet’s projects.
