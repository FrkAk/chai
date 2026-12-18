"""Where chai answers on this computer."""

import errno
import platform
import socket
import sys

# The port, unless the person chose another one. Files that cannot read this name it too
# (test_release_scripts.py). Other development servers rarely use it.
PORT = 24240
# What a person reads in place of 127.0.0.1. Names under .localhost mean this computer (RFC 6761).
# Only browsers know them by themselves, so programs get the number.
NAME = "chai.localhost"


def browser_host(port):
    """``NAME`` if a browser finds the chai on 127.0.0.1 with it, else the number.

    Chrome, Edge and Firefox know the name themselves. Safari asks the system, which knows it
    from macOS 26 on; to ask an older one could send the name out to the network.
    """
    # Python can read macOS 26 as 16. The one before is 15.
    if sys.platform == "darwin" and int(platform.mac_ver()[0].partition(".")[0] or 0) < 16:
        return "127.0.0.1"
    try:
        # A browser may try ::1 first, where chai does not listen.
        with socket.create_server(("::1", port), family=socket.AF_INET6):
            return NAME
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            print(
                f"Another program uses http://[::1]:{port}, so chai is not opened as {NAME}.",
                file=sys.stderr,
            )
            return "127.0.0.1"
    return NAME
