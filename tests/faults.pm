# Appended only to the fixture's installed copy.
{
    no warnings 'redefine';
    my $directory = __FILE__;
    $directory =~ s{/Plugin\.pm$}{};
    my $query = \&query;
    my $snapshot = \&_snapshot;

    if (open my $input, '<', "$directory/startup-fault") {
        my $fault = <$input>;
        if ($fault eq "version:10.0.0\n") {
            *query = sub {
                local $::VERSION = '10.0.0';
                my $manifest = XML::Simple::XMLin("$directory/install.xml");
                die "Manifest rejects simulated LMS $::VERSION\n"
                    unless Slim::Utils::PluginManager->_checkPluginVersion($manifest);
                $query->(@_);
            };
        } else {
            *_snapshot = sub { die "Playback unavailable\n" };
        }
    } else {
        *_snapshot = sub {
            die "Playback unavailable\n" if -e "$directory/query-fault";
            return $snapshot->(@_);
        };
    }
}

1;
