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

use POSIX qw(isfinite);
use Scalar::Util qw(blessed looks_like_number refaddr);
use Slim::Utils::Log ();

use constant PLUGIN_VERSION => '0.3.1';
my %tested = ('9.1.1' => 1);
my ($log, $startup_problem, $reported, $lms_version);

my $client = 'Slim::Player::Client';
my $player_class = 'Slim::Player::Player';
my $controller_class = 'Slim::Player::StreamingController';
my $song_class = 'Slim::Player::Song';
my $stream_class = 'Slim::Player::SongStreamController';
my $track_class = 'Slim::Schema::Track';
my $squeezebox2 = 'Slim::Player::Squeezebox2';
my $source = 'Slim::Player::Source';
my $proto = 'Slim::Networking::Slimproto';
my @statuses = qw(STATUS_READY STATUS_STREAMING STATUS_PLAYING STATUS_FAILED STATUS_FINISHED);

my %methods = (
    'Slim::Control::Request' => [qw(client)],
    $client => [qw(controller id isPlaying streamStartTimestamp)],
    $player_class => [qw(isPlayer)],
    $controller_class => [qw(playingSong streamingSong songStreamController master isPaused isStopped)],
    $song_class => [qw(status startOffset duration index track)],
    $stream_class => [qw(song)],
    $track_class => [qw(id url)],
);
my %functions = (
    $song_class => \@statuses,
    $squeezebox2 => [qw(songElapsedSeconds)],
    $source => [qw(playmode songTime)],
);

sub initPlugin {
    $lms_version = eval { read_value('main::VERSION', sub { $::VERSION }, \&text_value) };
    $startup_problem = $@;
    $log = eval {
        read_value('Slim::Utils::Log::addLogCategory', sub {
            Slim::Utils::Log->addLogCategory({
                category => 'plugin.exactposition',
                defaultLevel => 'WARN',
                description => 'Exact Position',
            });
        }, \&blessed);
    };
    $startup_problem ||= $@ if $@;
    my %classes = (%methods, %functions);
    for my $class (sort keys %classes) {
        # Some player classes are normally loaded on the first connection.
        my $file = $class;
        $file =~ s{::}{/}g;
        eval { read_value($class, sub { require "$file.pm" }, sub { 1 }) };
        $startup_problem ||= $@ if $@;
        for my $name (@{$methods{$class} // []}) {
            eval { implementation($class, $name) };
            $startup_problem ||= $@ if $@;
        }
        for my $name (@{$functions{$class} // []}) {
            eval { function_code($class, $name) };
            $startup_problem ||= $@ if $@;
        }
    }
    for my $name (qw(status heartbeat)) {
        eval { table($name) };
        $startup_problem ||= $@ if $@;
    }
    eval {
        read_value('Slim::Control::Request::addDispatch', sub {
            Slim::Control::Request::addDispatch(['exactposition', '?'], [0, 1, 0, \&query]);
        }, sub { 1 });
    };
    if (my $dispatch_problem = $@) {
        $startup_problem ||= $dispatch_problem;
        report_problem($startup_problem);
    }
}

sub query {
    my ($request) = @_;
    my ($fields, $problem);
    if ($startup_problem) {
        $problem = $startup_problem;
    } else {
        $fields = eval {
            local $SIG{__WARN__} = sub { die "playback_snapshot\n" };
            snapshot($request);
        };
        $problem = $@;
        if ($problem && (ref($problem) || $problem !~ /\A[\w:.]+\n\z/)) {
            $problem = "playback_snapshot\n";
        }
    }
    if ($problem) {
        report_problem($problem);
        chomp $problem;
        $fields = { state => 'unsupported', missing => $problem };
    }
    my %result = (
        version => 2,
        lms_version => $lms_version // 'unknown',
        plugin_version => PLUGIN_VERSION,
        tested => $tested{$lms_version // ''} // 0,
        %$fields,
    );
    eval {
        local $SIG{__WARN__} = sub { die "request transport warning\n" };
        $request->addResult($_, $result{$_}) for sort keys %result;
        $request->setStatusDone;
    };
    report_problem("Slim::Control::Request response delivery\n") if $@;
}

sub report_problem {
    my ($problem) = @_;
    return if $reported || !$log;
    $reported = 1;
    chomp $problem;
    eval {
        local $SIG{__WARN__} = sub { die "logger warning\n" };
        $log->warn("Exact Position unsupported: $problem");
    };
}

sub read_value {
    my ($dependency, $read, $valid) = @_;
    my $value;
    my $ok = eval {
        local $SIG{__WARN__} = sub { die "$dependency\n" };
        $value = $read->();
        $valid->($value);
    };
    die "$dependency\n" unless $ok;
    return $value;
}

sub implementation {
    my ($class, $name, $object) = @_;
    return read_value("${class}::$name", sub { ($object // $class)->can($name) },
        sub { ref($_[0]) eq 'CODE' });
}

sub method {
    my ($class, $name, $object, $valid, @args) = @_;
    my $code = implementation($class, $name, $object);
    return read_value("${class}::$name", sub { $code->($object, @args) }, $valid);
}

sub function {
    my ($class, $name, $valid, @args) = @_;
    my $code = function_code($class, $name);
    return read_value("${class}::$name", sub { $code->(@args) }, $valid);
}

sub function_code {
    my ($class, $name) = @_;
    return read_value("${class}::$name", sub { symbol_slot($class, $name, 'CODE') },
        sub { ref($_[0]) eq 'CODE' });
}

sub symbol_slot {
    my ($class, $name, $slot) = @_;
    no strict 'refs';
    return unless exists ${"${class}::"}{$name};
    return *{"${class}::$name"}{$slot};
}

sub table {
    my ($name) = @_;
    # Looking up an existing hash slot does not create an entry for a player.
    return read_value("${proto}::$name", sub { symbol_slot($proto, $name, 'HASH') },
        sub { ref($_[0]) eq 'HASH' && !tied(%{$_[0]}) });
}

sub text_value { defined $_[0] && !ref($_[0]) && length($_[0]) }
sub number { defined $_[0] && !ref($_[0]) && looks_like_number($_[0]) && isfinite($_[0]) }
sub optional_number { !defined $_[0] || number($_[0]) }
sub optional_object { !defined $_[0] || blessed($_[0]) }
sub boolean { defined $_[0] && !ref($_[0]) && $_[0] =~ /\A(?:0|1)?\z/ }

sub snapshot {
    my ($request) = @_;
    my $player = method('Slim::Control::Request', 'client', $request, \&optional_object);
    return {state => 'no_player'} unless $player &&
        method($player_class, 'isPlayer', $player, \&boolean);

    my $id = method($client, 'id', $player, \&text_value);
    my $controller = method($client, 'controller', $player, \&blessed);
    my $playing = method($controller_class, 'playingSong', $controller, \&optional_object);
    my $streaming = method($controller_class, 'streamingSong', $controller, \&optional_object);
    my $stream = method($controller_class, 'songStreamController', $controller, \&optional_object);
    # playmode calls these methods too. Name a missing method before delegating.
    implementation($controller_class, 'isPaused', $controller);
    implementation($controller_class, 'isStopped', $controller);
    my $mode = function($source, 'playmode', sub {
        text_value($_[0]) && $_[0] =~ /\A(?:play|pause|stop)\z/
    }, $player);

    my %fields = (
        state => !$playing ? 'empty' : $mode eq 'stop' ? 'stopped' : 'loaded',
        mode => $mode,
        waitingtoplay => method($client, 'isPlaying', $player, \&boolean)
            && !method($client, 'isPlaying', $player, \&boolean, 'really') ? 1 : 0,
    );

    my $master = method($controller_class, 'master', $controller, \&blessed);
    my $statuses = table('status');
    my $heartbeats = table('heartbeat');
    my $status = play_point($statuses, $player);
    if ($status && defined $status->{jiffies}) {
        $fields{elapsed_ms} = $status->{elapsed_milliseconds};
        $fields{jiffies_ms} = $status->{jiffies};
        my $received = read_value("${proto}::heartbeat", sub { $heartbeats->{$id} }, \&optional_number);
        $fields{received_s} = decimal($received) if defined $received;
    }

    my $duration = $playing ? method($song_class, 'duration', $playing, \&optional_number) : undef;
    if ($playing) {
        $fields{duration_s} = 0 + $duration if defined $duration;
        my %status_codes;
        for my $name (@statuses) {
            my $value = function($song_class, $name, \&number);
            die "${song_class}::$name\n" if exists $status_codes{$value};
            $status_codes{$value} = $name;
        }
        song_fields(\%fields, '', $playing, $stream, $mode, \%status_codes);
        if ($streaming && refaddr($streaming) != refaddr($playing)) {
            song_fields(\%fields, 'streaming_', $streaming, $stream, $mode, \%status_codes);
        }
    }
    my $connected = method($client, 'streamStartTimestamp', $player, \&optional_number);
    $fields{connected_jiffies_ms} = 0 + $connected if defined $connected;

    my $time;
    my $squeezebox_clock = UNIVERSAL::isa($master, $squeezebox2);
    function_code($squeezebox2, 'songElapsedSeconds');
    # LMS's Squeezebox2 clock can create an empty entry before the first STAT.
    if (!play_point($statuses, $master) && $squeezebox_clock
        && !method($controller_class, 'isPaused', $controller, \&boolean)
        && !method($controller_class, 'isStopped', $controller, \&boolean)) {
        $time = $playing ? method($song_class, 'startOffset', $playing, \&number) : 0;
        $time = $duration if $duration && $time > $duration;
    } else {
        $time = function($source, 'songTime', \&optional_number, $player);
    }
    $fields{time_s} = $time if defined $time;

    return \%fields;
}

sub play_point {
    my ($statuses, $player) = @_;
    my $status = read_value("${proto}::status", sub { $statuses->{$player} },
        sub { !defined $_[0] || (ref($_[0]) eq 'HASH' && !tied(%{$_[0]})) });
    if ($status && (defined $status->{jiffies} || defined $status->{elapsed_milliseconds})) {
        for my $field (qw(jiffies elapsed_milliseconds)) {
            read_value("${proto}::status.$field", sub { $status->{$field} }, \&number);
        }
    }
    return $status;
}

sub decimal {
    my ($value) = @_;
    my $text = "$value";
    # Preserve the precision needed for a numeric round trip.
    return $text == $value ? "$text" : sprintf('%.17g', $value);
}

sub song_fields {
    my ($fields, $prefix, $song, $stream, $mode, $codes) = @_;
    my $status = method($song_class, 'status', $song, sub { number($_[0]) && exists $codes->{$_[0]} });
    my $owner = $stream ? method($stream_class, 'song', $stream, \&blessed) : undef;
    my $opened = $mode ne 'stop' && $owner && (
        ($codes->{$status} eq 'STATUS_STREAMING' && refaddr($owner) == refaddr($song))
        || $codes->{$status} eq 'STATUS_PLAYING'
        || $codes->{$status} eq 'STATUS_FINISHED'
    );

    $fields->{$prefix . 'opened'} = $opened ? 1 : 0;
    $fields->{$prefix . 'start_s'} = decimal(method($song_class, 'startOffset', $song, \&number)) if $opened;
    $fields->{$prefix . 'index'} = method($song_class, 'index', $song, \&number);
    my $track = method($song_class, 'track', $song, \&optional_object);
    if ($track) {
        my $id = method($track_class, 'id', $track, \&optional_number);
        $fields->{$prefix . 'track_id'} = $id if defined $id;
        $fields->{$prefix . 'url'} = method($track_class, 'url', $track, \&text_value);
    }
}

1;
