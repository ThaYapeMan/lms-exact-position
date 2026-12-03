package Plugins::ExactPosition::Plugin;

use strict;
use warnings;
use base 'Slim::Plugin::Base';

use Slim::Control::Request;
use Slim::Networking::Slimproto;
use Slim::Player::Song;
use Slim::Player::Source;

sub initPlugin {
    Slim::Control::Request::addDispatch(
        ['exactposition', '?'], [0, 1, 0, \&query]
    );
}

sub query {
    my ($request) = @_;
    $request->addResult('version', 1);

    my $player = $request->client;
    unless ($player && $player->isPlayer) {
        $request->addResult('state', 'no_player');
        $request->setStatusDone;
        return;
    }

    my $controller = $player->controller;
    my $playing = $controller->playingSong;
    my $streaming = $controller->streamingSong;
    my $stream = $controller->songStreamController;
    my $mode = Slim::Player::Source::playmode($player);

    $request->addResult('state', !$playing ? 'empty' : $mode eq 'stop' ? 'stopped' : 'loaded');
    $request->addResult('mode', $mode);
    $request->addResult('waitingtoplay', $player->isPlaying && !$player->isPlaying('really') ? 1 : 0);

    my $master = $controller->master;
    # A direct read avoids autovivifying a status entry before the first packet.
    my $status = $Slim::Networking::Slimproto::status{$player};
    if ($status && defined $status->{jiffies}) {
        $request->addResult('elapsed_ms', $status->{elapsed_milliseconds});
        $request->addResult('jiffies_ms', $status->{jiffies});
        my $received = $Slim::Networking::Slimproto::heartbeat{$player->id};
        $request->addResult('received_s', decimal($received)) if defined $received;
    }

    my $duration = $playing ? $playing->duration : undef;
    my $time;
    # A missing play point means zero elapsed for these players. Skip the
    # standard clock read in that case so it cannot create a status entry.
    if (!$Slim::Networking::Slimproto::status{$master} && $master->isa('Slim::Player::Squeezebox2')
        && !$controller->isPaused && !$controller->isStopped) {
        $time = $playing ? $playing->startOffset || 0 : 0;
        $time = $duration if $duration && $time > $duration;
    } else {
        $time = Slim::Player::Source::songTime($player);
    }
    $request->addResult('time_s', $time) if defined $time;

    if ($playing) {
        $request->addResult('duration_s', 0 + $duration) if defined $duration;
        songResult($request, '', $playing, $stream, $mode);
    }
    if ($streaming && $playing && $streaming != $playing) {
        songResult($request, 'streaming_', $streaming, $stream, $mode);
    }

    $request->setStatusDone;
}

sub decimal {
    my ($value) = @_;
    my $text = "$value";
    # Perl's default numeric stringification may use fewer digits than a
    # floating-point value needs for a round trip through either transport.
    return $text == $value ? "$text" : sprintf('%.17g', $value);
}

sub songResult {
    my ($request, $prefix, $song, $stream, $mode) = @_;
    my $status = $song->status;
    my $opened = $mode ne 'stop' && $stream && (
        ($stream->song == $song && $status == Slim::Player::Song::STATUS_STREAMING)
        || $status == Slim::Player::Song::STATUS_PLAYING
        || $status == Slim::Player::Song::STATUS_FINISHED
    );

    $request->addResult($prefix . 'opened', $opened ? 1 : 0);
    $request->addResult($prefix . 'start_s', decimal($song->startOffset)) if $opened;
    $request->addResult($prefix . 'index', $song->index);

    my $track = $song->track;
    if ($track) {
        $request->addResult($prefix . 'track_id', $track->id) if defined $track->id;
        $request->addResult($prefix . 'url', $track->url);
    }
}

1;
