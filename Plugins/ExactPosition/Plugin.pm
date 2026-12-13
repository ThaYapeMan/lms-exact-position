# Exact Position, a plugin for Lyrion Music Server
# Copyright (C) 2026 Jaap van Vliet
#
# This program is free software; you can redistribute it and/or modify it under the terms of
# version 2 of the GNU General Public License as published by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
# even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.

package Plugins::ExactPosition::Plugin;

use strict;
use warnings;
use base 'Slim::Plugin::Base';

use Slim::Utils::Log;

use constant PLUGIN_VERSION => '0.4.0';
my %tested = ('9.1.1' => 1);
my $warned;
my $log = Slim::Utils::Log->addLogCategory({
    category => 'plugin.exactposition',
    defaultLevel => 'WARN',
    description => 'PLUGIN_EXACTPOSITION',
});

sub initPlugin {
    my $class = shift;
    $class->SUPER::initPlugin();

    # The installation probe also works without a player.
    Slim::Control::Request::addDispatch(['exactposition', '?'], [0, 1, 0, \&query]);
}

sub query {
    my ($request) = @_;
    my $fields = eval { snapshot($request->client) };
    if ($@) {
        my $error = substr($@, 0, 120);
        $error =~ s/[\r\n].*//s;
        $fields = { state => 'unsupported', missing => $error };
        unless ($warned) {
            $log->warn("Exact Position unsupported: $error");
            $warned = 1;
        }
    }

    $fields->{version} = 2;
    $fields->{plugin_version} = PLUGIN_VERSION;
    $fields->{lms_version} = $::VERSION;
    $fields->{tested} = $tested{$::VERSION} // 0;
    $request->addResult($_, $fields->{$_}) for sort keys %$fields;
    $request->setStatusDone;
}

sub snapshot {
    my ($client) = @_;
    return { state => 'no_player' } unless $client && $client->isPlayer;

    my $controller = $client->controller;
    my $playing = $controller->playingSong;
    my $mode = Slim::Player::Source::playmode($client);
    my %fields = (
        mode => $mode,
        state => !$playing ? 'empty' : $mode eq 'stop' ? 'stopped' : 'loaded',
    );

    my $connected = $client->streamStartTimestamp;
    $fields{connected_jiffies_ms} = 0 + $connected if defined $connected;

    if ($playing) {
        my $stream = $controller->songStreamController;
        my $owner = $stream && $stream->song;
        my $streaming = $controller->streamingSong;
        song_fields(\%fields, '', $playing, $owner);
        song_fields(\%fields, 'streaming_', $streaming, $owner) if $streaming && $streaming != $playing;
    }
    return \%fields;
}

sub song_fields {
    my ($fields, $prefix, $song, $owner) = @_;
    my $status = $song->status;
    my $opened = $fields->{mode} ne 'stop' && $owner && (
        ($status == Slim::Player::Song::STATUS_STREAMING() && $owner == $song)
        || $status == Slim::Player::Song::STATUS_PLAYING()
        || $status == Slim::Player::Song::STATUS_FINISHED()
    );

    $fields->{$prefix . 'opened'} = $opened ? 1 : 0;
    if ($opened) {
        my $offset = $song->startOffset;
        my $text = "$offset";
        # Keep the short spelling when it round-trips exactly.
        $fields->{$prefix . 'start_s'} = $text == $offset ? "$text" : sprintf('%.17g', $offset);
    }
    $fields->{$prefix . 'index'} = $song->index;
    if (my $track = $song->track) {
        my $id = $track->id;
        $fields->{$prefix . 'track_id'} = $id if defined $id;
        $fields->{$prefix . 'url'} = $track->url;
    }
}

1;
