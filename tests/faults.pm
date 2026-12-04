# Appended only to the plugin copy installed in the compatibility fixture.
# Scope a missing LMS member to the plugin call so native LMS keeps using it.
use mro ();

sub fixture_without_members {
    my ($members, $callback, @args) = @_;
    return $callback->(@args) unless @$members;
    my ($member, @rest) = @$members;
    no strict 'refs';
    local *{$member};
    return fixture_without_members(\@rest, $callback, @args);
}

{
    no warnings 'redefine';
    my $init = \&initPlugin;
    my $query = \&query;
    my $directory = __FILE__;
    $directory =~ s{/Plugin\.pm$}{};

    my $with_fault = sub {
        my ($file, $callback, @args) = @_;
        open my $input, '<', "$directory/$file" or return $callback->(@args);
        my $symbol = <$input>;
        chomp $symbol;
        no strict 'refs';
        if ($symbol eq 'version:10.0.0') {
            local $::VERSION = '10.0.0';
            my $manifest = XML::Simple::XMLin("$directory/install.xml");
            die "Manifest rejects simulated LMS $::VERSION\n"
                unless Slim::Utils::PluginManager->_checkPluginVersion($manifest);
            return $callback->(@args);
        }
        if ($symbol =~ /\Astatus:(jiffies|elapsed_milliseconds)\z/) {
            my $field = $1;
            my $client = $args[0]->client;
            local %Slim::Networking::Slimproto::status = %Slim::Networking::Slimproto::status;
            my %record = %{$Slim::Networking::Slimproto::status{$client}};
            delete $record{$field};
            $Slim::Networking::Slimproto::status{$client} = \%record;
            return $callback->(@args);
        }
        if ($symbol eq 'mode:warning') {
            local *Slim::Player::Source::playmode = sub { warn "fixture warning\n"; return 'play' };
            return $callback->(@args);
        }
        if ($symbol eq 'offset:malformed') {
            local *Slim::Player::Song::startOffset = sub { return 'invalid' };
            return $callback->(@args);
        }
        if ($symbol eq 'connected:malformed') {
            local *Slim::Player::Client::streamStartTimestamp = sub { return 'invalid' };
            return $callback->(@args);
        }
        require Slim::Player::Song if $file eq 'startup-fault' && $symbol eq 'Slim::Player::Song::startOffset';
        my @members = ($symbol);
        if ($symbol =~ /\ASlim::Schema::Track::(id|url)\z/) {
            my $method = $1;
            @members = map { "${_}::$method" } @{mro::get_linear_isa('Slim::Schema::Track')};
        }
        return fixture_without_members(\@members, $callback, @args);
    };

    *initPlugin = sub { $with_fault->('startup-fault', $init, @_) };
    *query = sub { $with_fault->('query-fault', $query, @_) };
}

1;
