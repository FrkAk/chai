"""Let the desktop start chai at login."""

from ..home import chai_home
from ..web import at_login
from .client import USAGE, Failure, base_url
from .start import control_path


def add_parser(subparsers):
    """Add ``chai at-login`` and its choice."""
    parser = subparsers.add_parser(
        "at-login",
        help="let chai start when you log in, or not",
        description="Write or delete the one file that starts chai at login, on macOS and on a "
        "Linux desktop. No browser opens then. It takes PATH and the settings of chai from this "
        "terminal, but no password or key.",
    )
    parser.add_argument("state", choices=("on", "off"))
    return parser


def state():
    """Report the same entry the dashboard can change."""
    try:
        choice = at_login.read()
        if choice == "off":
            return "Start at login: off"
        if choice == "other":
            return at_login.OTHER
    except at_login.Blocked as error:
        return f"Start at login: {error}"
    return f"Start at login: on. Log: {chai_home(create=False) / 'login.log'}"


def run(args) -> int:
    """Set the login entry for the copy and workspace of this terminal."""
    on = args.state == "on"
    if on and control_path(base_url()) is None:
        raise Failure("Set CHAI_URL to an http:// address on this machine.", USAGE)
    try:
        at_login.change(on)
    except at_login.Invalid as error:
        raise Failure(str(error), USAGE) from None
    except at_login.Blocked as error:
        raise Failure(str(error)) from None
    except OSError:
        raise Failure("Cannot change the start at login. Check file permissions.") from None
    if not on:
        print("Chai does not start at login.")
        return 0
    print(
        f"Chai starts at your next login, without opening a browser. The file for it is {at_login.place()}.\n"
        "Run this again after you move the chai folder or update Node.\n"
        "To turn it off, run uv run chai at-login off"
    )
    return 0
