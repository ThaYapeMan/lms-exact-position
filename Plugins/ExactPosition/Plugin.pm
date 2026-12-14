# Exact Position, a plugin for Lyrion Music Server
# Copyright (C) 2026 Jaap van Vliet
#
# This program is free software; you can redistribute it and/or modify it under the terms of
# version 2 of the GNU General Public License as published by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
# even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.

# Exact Position reports the start offset LMS used for a player's current track.
# Clients can query exactposition ? after a seek while elapsed time is stale.
# version               Reply format (2)
# plugin_version        Installed Exact Position version
# lms_version           Running LMS version
# tested                1 if the suite passed on this LMS version, otherwise 0
# state                 no_player, empty, stopped, loaded or unsupported
# missing               Error message for an unsupported query
# mode                  Player mode (play, pause or stop)
# connected_jiffies_ms  Player clock in milliseconds at the latest reported connection
# opened                1 if LMS opened the playing song, otherwise 0
# start_s               Start offset in decimal seconds when opened
# index                 Zero-based playlist index
# track_id              LMS track ID, if available
# url                   Track URL
# streaming_opened      Open flag for a different song being streamed
# streaming_start_s     Its start offset in decimal seconds when opened
# streaming_index       Its zero-based playlist index
# streaming_track_id    Its LMS track ID, if available
# streaming_url         Its URL

package Plugins::ExactPosition::Plugin;

use strict;
use base 'Slim::Plugin::Base';

use Slim::Utils::Log;

my $pluginVersion;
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
	$pluginVersion = $class->_pluginDataFor('version');

	# The installation probe also works without a player.
	Slim::Control::Request::addDispatch(['exactposition', '?'], [0, 1, 0, \&query]);
}

sub query {
	my ($request) = @_;
	my $fields = eval { _snapshot($request->client) };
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
	$fields->{plugin_version} = $pluginVersion;
	$fields->{lms_version} = $::VERSION;
	$fields->{tested} = $tested{$::VERSION} // 0;
	$request->addResult($_, $fields->{$_}) for sort keys %$fields;
	$request->setStatusDone;
}

sub _snapshot {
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
		_songFields(\%fields, '', $playing, $owner);
		_songFields(\%fields, 'streaming_', $streaming, $owner) if $streaming && $streaming != $playing;
	}
	return \%fields;
}

sub _songFields {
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
