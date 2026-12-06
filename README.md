<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/yeney-dark.svg">
  <img src="docs/yeney-light.svg" alt="" width="32" height="32">
</picture>
Exact Position
</h1>

Gives the exact playback position LMS holds for each player: where the current track was started and how far the player has played since, as two separate figures. LMS itself only gives their sum, which is briefly wrong after a seek. Read-only: changes nothing in LMS. Originally made for YeneY (Sonos speakers as LMS players) and LampaStream (music-reactive Philips Hue lighting).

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
exactposition lms_version:9.1.1 plugin_version:0.3.3 state:no_player tested:1 version:2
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

It reports the start offset LMS assigned to an opened playback run alongside the stored player play point and LMS's reported time.

On the LMS CLI, send `<playerid> exactposition ?`. On JSON-RPC, call `slim.request` with `["<playerid>", ["exactposition", "?"]]` as its parameters. CLI values are URL-escaped `key:value` tokens. JSON-RPC returns the fields in `result`. Optional fields are omitted when unavailable.

| Field | Meaning |
| --- | --- |
| `version` | Response format version, integer `2`. Format 2 adds `connected_jiffies_ms` to format 1. |
| `lms_version` | The running LMS version. Uses `unknown` if LMS does not supply a version. |
| `plugin_version` | Exact Position version, currently `0.3.3`. |
| `tested` | `1` for an LMS version that passed the suite (currently 9.1.1), otherwise `0`. |
| `state` | `no_player`, `empty` (no song in the controller queue), `stopped` (a retained song in stop mode), `loaded`, or `unsupported`. |
| `missing` | The LMS dependency that is unavailable, raises an error or warning, or returns an unexpected value. Present for `unsupported` only. |
| `mode` | LMS status mode, `play`, `pause` or `stop`. |
| `waitingtoplay` | `1` when LMS status would include `waitingToPlay:1`, otherwise `0`. |
| `time_s` | LMS's `time ?` in seconds, including its normal extrapolation, pause and duration rules. |
| `duration_s` | Duration of the playing song in seconds, according to LMS. |
| `elapsed_ms` | Raw elapsed milliseconds stored from the named player's last accepted SlimProto status packet. |
| `jiffies_ms` | Raw player clock reading from that packet, in milliseconds since player startup within its wraparound interval. |
| `received_s` | LMS heartbeat timestamp, Unix seconds as decimal text. LMS updates it on accepted status and on player connection. |
| `opened` | `1` when LMS shows an opened playing run, otherwise `0`. Present when there is a playing song object. |
| `start_s` | That song's LMS start offset in seconds, as decimal text, with no plugin rounding or duration cap. Present only when `opened=1`. |
| `connected_jiffies_ms` | Player clock reading in milliseconds from the connected report LMS has stored for its latest start sent to this player. Absent while LMS has no connected report for that start. |
| `index` | Zero-based LMS playlist index of the playing song. |
| `track_id` | LMS database ID for the playlist track, when available. |
| `url` | LMS URL of the playlist track. |
| `streaming_opened`, `streaming_start_s`, `streaming_index`, `streaming_track_id`, `streaming_url` | The corresponding fields when the streaming and playing song objects differ. |

With no player, the answer contains the four version and test fields and `state=no_player`. JSON-RPC gives this same answer for an unknown player. For an unknown player on the native CLI, LMS echoes the command before plugin dispatch. LMS may log its built-in unknown-command warning if CLI warning logging is enabled. An empty player has mode and waiting fields and no song fields. A stopped player can still have song metadata and raw status from earlier playback.

An `unsupported` answer contains the four version and test fields, `state` and `missing`. Playback and start-position fields are omitted. The plugin checks LMS dependencies at startup, guards playback reads at query time and logs the first incompatibility at most once per LMS start.

On LMS 9.1.1 and later, Exact Position is eligible to load. On an untested version, it answers in full when the compatibility checks pass and sets `tested=0`. Callers decide whether to accept the result. A change in the meaning of a value can pass the checks if LMS keeps the same names and returns values of the same shape. Run the suite on the upgraded LMS to check for those changes.

### Opened runs

`opened` describes the playing run at query time. T6 observes three states.

- **Open.** `opened=1` and `start_s` is present. Pausing and resuming can retain that open run and its offset.
- **Closed during a reopen.** When LMS closes the stream after a seek during pause, `opened=0` and `start_s` is omitted.
- **Open again.** Once LMS reopens the song on resume, `opened=1` and `start_s` is the offset of the reopened run.

The song fields `index`, `track_id` and `url` name the song. For an opened run, read `connected_jiffies_ms` together with those fields and `start_s`. The clock reading belongs to the addressed player. If LMS starts streaming the next song ahead of playback, the stored reading follows that latest start while the playing fields can still describe the earlier song.

On the same track, the clock reading identifies the start except when two starts are closer together than the time a connected report takes to arrive. In that case LMS can pair the earlier start's clock reading with the later start's offset.

Raw status can still describe a previous run. For synchronized players, LMS's reported time uses the group master's clock, while the raw fields describe the addressed player.

## LMS behavior

In LMS 9.1.1, `Song::open` installs the start offset and marks the song as streaming after creating a stream controller. `StreamingController::_Stream` installs that controller once the player's stream start succeeds. Exact Position checks the song's status and controller ownership together for a streaming song. While a controller is installed, a song LMS has moved into playing or finished status can retain its start offset while a different song is streaming ahead.

The stream controller's Perl reference identifies that object during its lifetime. LMS drops it on close or when another song opens, and Perl can reuse its address. LMS also reuses song objects for some seeks. These objects cannot serve as persistent or unique opened-run identifiers.

The handler reads LMS playback and playlist state. When a query names a player, LMS itself updates that player's last activity timestamp in its CLI and JSON-RPC dispatchers. LMS can log the request itself if protocol logging is enabled.

## LMS dependencies

| LMS package | Names | Purpose |
| --- | --- | --- |
| `main` | `$VERSION` | Identify the running LMS and determine `tested`. |
| `Slim::Plugin::Base` | `initPlugin` lifecycle | Load the plugin and run its startup checks. |
| `Slim::Control::Request` | `addDispatch`, `client`, `addResult`, `setStatusDone` | Use the standard query APIs to register the command, resolve the addressed client and send the answer. |
| `Slim::Utils::Log` | `addLogCategory`, logger `warn` | Register the category and log the first compatibility problem. |
| `Slim::Player::Player` | `isPlayer` | Distinguish an LMS player from other clients. |
| `Slim::Player::Client` | `controller`, `id`, `isPlaying` | Read the playback controller, look up the player's heartbeat, and detect waiting to play. |
| `Slim::Player::Client` | `streamStartTimestamp` | Read the addressed player's stored connected-report clock reading. |
| `Slim::Player::StreamingController` | `playingSong`, `streamingSong`, `songStreamController`, `master`, `isPaused`, `isStopped` | Use read accessors for the song queue, installed stream controller, sync master, and clock fallback conditions. |
| `Slim::Player::Source` | `playmode`, `songTime` | Read LMS's normal mode and elapsed time. The mode query supplies only the player argument. |
| `Slim::Player::Squeezebox2` | Player class, `songElapsedSeconds` | Identify the family whose clock read can create a play-point entry. Before its first stored play point, use the open offset or zero, with LMS's duration cap, while the controller is neither paused nor stopped. |
| `Slim::Player::Song` | `status`, `STATUS_READY`, `STATUS_STREAMING`, `STATUS_PLAYING`, `STATUS_FAILED`, `STATUS_FINISHED`, `startOffset`, `duration`, `index`, `track` | Use LMS accessors and status constants to establish whether a run is open and read the song's offset, duration and identity. |
| `Slim::Player::SongStreamController` | `song` | Use the read accessor to identify the installed stream's owner. |
| `Slim::Schema::Track` | `id`, `url` | Use the track accessors to identify the playlist row. |
| `Slim::Networking::Slimproto` | `%status` with `jiffies` and `elapsed_milliseconds`, `%heartbeat` | Read raw play points and receipt timestamps. The direct status read avoids creating a player entry through `getPlayPointData`. The plugin reads the heartbeat table for the stored timestamp. |

The LMS plugin loader, request registration, response delivery and logger are the host APIs for these checks. A host that removes registration or response delivery cannot carry a compatibility answer through this query.

## Tests and licence

The integration suite uses the cached Linux distribution of **LMS 9.1.1**. Other versions are untested. Run `tests/run` from the checkout. It requires Python 3, Perl and the cached LMS dependencies, FFmpeg, a YeneY checkout with the Exact Position test fixture hooks, its corresponding built binary and test dependencies, and Linux network namespace tooling with passwordless sudo. To test another LMS release, point `EXACTPOS_LMS` to its unpacked local distribution, set `EXACTPOS_LMS_VERSION` to its version string, and run `tests/run` with that release’s Perl dependencies available. Set `EXACTPOS_BRIDGE` to select the bridge checkout. The suite uses a loopback-only namespace and generates its media in the transcript directory.

Exact Position, a plugin for Lyrion Music Server
Copyright (C) 2026 Jaap van Vliet

This program is free software; you can redistribute it and/or modify it under the terms of
version 2 of the GNU General Public License as published by the Free Software Foundation.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
General Public License for more details.

See `LICENSE` for the full licence text.

The YeneY mark and name identify Jaap van Vliet’s projects.
