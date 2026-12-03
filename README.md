# Exact Position

Exact Position is a read-only Lyrion Music Server (LMS) plugin. It reports the start offset LMS assigned to an opened playback run alongside the stored player play point and LMS's reported time.

## Query

On the LMS CLI, send `<playerid> exactposition ?`. On JSON-RPC, call `slim.request` with `["<playerid>", ["exactposition", "?"]]` as its parameters. CLI values are URL-escaped `key:value` tokens. JSON-RPC returns the fields in `result`. Optional fields are omitted when unavailable.

| Field | Meaning |
| --- | --- |
| `version` | Response format version, integer `1`. |
| `state` | `no_player`, `empty` (no song in the controller queue), `stopped` (a retained song in stop mode), or `loaded`. |
| `mode` | LMS status mode, `play`, `pause` or `stop`. |
| `waitingtoplay` | `1` when LMS status would include `waitingToPlay:1`, otherwise `0`. |
| `time_s` | LMS's `time ?` in seconds, including its normal extrapolation, pause and duration rules. |
| `duration_s` | Duration of the playing song in seconds, according to LMS. |
| `elapsed_ms` | Raw elapsed milliseconds stored from the named player's last accepted SlimProto status packet. |
| `jiffies_ms` | Raw player clock reading from that packet, in milliseconds since player startup within its wraparound interval. |
| `received_s` | LMS heartbeat timestamp, Unix seconds as decimal text. LMS updates it on accepted status and on player connection. |
| `opened` | `1` when LMS shows an opened playing run, otherwise `0`. Present when there is a playing song object. |
| `start_s` | That song's LMS start offset in seconds, as decimal text, with no plugin rounding or duration cap. Present only when `opened=1`. |
| `index` | Zero-based LMS playlist index of the playing song. |
| `track_id` | LMS database ID for the playlist track, when available. |
| `url` | LMS URL of the playlist track. |
| `streaming_opened`, `streaming_start_s`, `streaming_index`, `streaming_track_id`, `streaming_url` | The corresponding fields when the streaming and playing song objects differ. |

With no player, the answer contains `version` and `state=no_player` only. JSON-RPC gives this same answer for an unknown player. For an unknown player on the native CLI, LMS echoes the command before plugin dispatch. LMS may log its built-in unknown-command warning if CLI warning logging is enabled. An empty player has mode and waiting fields and no song fields. A stopped player can still have song metadata and raw status from earlier playback.

### Opened runs

`opened` describes the playing run at query time. T6 observes three states.

- **Open.** `opened=1` and `start_s` is present. Pausing and resuming can retain that open run and its offset.
- **Closed during a reopen.** When LMS closes the stream after a seek during pause, `opened=0` and `start_s` is omitted.
- **Open again.** Once LMS reopens the song on resume, `opened=1` and `start_s` is the offset of the reopened run.

Format version 1 carries no run identity because LMS exposes no guaranteed per-open identifier. Assigning one in the plugin would require observing opens and retaining state.

The song fields `index`, `track_id` and `url` name the song. Callers that need to associate an answer with a particular run do so by timing their query.

Raw status can still describe a previous run. For synchronized players, LMS's reported time uses the group master's clock, while the raw fields describe the addressed player.

## LMS behavior

In LMS 9.1.1, `Song::open` installs the start offset and marks the song as streaming after creating a stream controller. `StreamingController::_Stream` installs that controller once the player's stream start succeeds. Exact Position checks the song's status and controller ownership together for a streaming song. While a controller is installed, a song LMS has moved into playing or finished status can retain its start offset while a different song is streaming ahead.

The stream controller's Perl reference identifies that object during its lifetime. LMS drops it on close or when another song opens, and Perl can reuse its address. LMS also reuses song objects for some seeks. These objects cannot serve as persistent or unique opened-run identifiers.

The handler reads LMS playback and playlist state. When a query names a player, LMS itself updates that player's last activity timestamp in its CLI and JSON-RPC dispatchers. LMS can log the request itself if protocol logging is enabled.

## Install or remove by hand

Stop LMS. Copy the repository's `Plugins/ExactPosition` directory to the LMS cache directory under `InstalledPlugins/Plugins/ExactPosition`. It must contain `Plugin.pm` and `install.xml`. Restart LMS and check that Exact Position is enabled on the Plugins page.

To remove it, stop LMS, delete that `ExactPosition` directory and restart LMS.

## Tests and licence

The integration suite uses the cached Linux distribution of **LMS 9.1.1**. Other versions are untested. Run `tests/run` from the checkout. It requires Python 3, Perl and the cached LMS dependencies, FFmpeg, an unchanged YeneY checkout at `b74e727` with its corresponding fixture binary and test dependencies and Linux network namespace tooling with passwordless sudo. Set `EXACTPOS_LMS` or `EXACTPOS_BRIDGE` to supply those paths. The suite uses a loopback-only namespace and generates its media in the transcript directory.

Licensed under the GNU General Public License, version 2. See `LICENSE`.
