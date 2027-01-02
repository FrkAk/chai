"""The layering of .claude/rules/layout.md, read from the source without importing it.

Services never import the interfaces, MCP or FastAPI routing; the core never starts a
model, browser or TeX runtime, and never imports the modules that run outside it (the
preparation runner and the chai CLI). HTTP clients are limited to the provider gate,
the release check and the CLI's client of this service's own REST API.
"""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "chai"
# The hosts that bind services to REST and MCP.
INTERFACES = {
    "__main__.py",
    "web/app.py",
    "web/background.py",
    "web/mcp_server.py",
    "web/openapi.py",
}
# The modules of the provider gate (jobs/discovery/network.py: httpx with pinned addresses;
# jobs/collectors/pinning.py: the requests and curl sessions used by job site readers).
GATE = {"jobs/discovery/network.py", "jobs/collectors/pinning.py"}
HTTP_CLIENTS = {"httpx", "requests", "urllib3", "curl_cffi", "aiohttp", "http.client", "socket"}
RUNTIMES = {"subprocess", "multiprocessing", "anthropic", "openai", "transformers", "torch"}
RUNTIMES |= {"llama_cpp", "ollama", "playwright", "selenium", "pyppeteer"}
SPAWNS = {"system", "popen", "execv", "execvp", "execl", "spawnv", "spawnl", "startfile"}
# The modules that run outside the service, a path ending in "/" naming a package: the
# local preparation runner, which starts its tools as separate
# processes, and the chai CLI. The service can probe versions, sign-ins and plan limits.
RUNNER = {
    "desk/render.py",
    "assistant/harness.py",
    "assistant/execution.py",
    "assistant/adapters/codex/turn.py",
    "cli/",
    *(
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.glob("assistant/adapters/*/runner.py")
    ),
}
# Only fixed commands leave the service, including the local checkout check and update.
HELPER = "assistant/helper.py"
PROCESS_IMPORTS = {"DEVNULL", "PIPE", "Popen", "TimeoutExpired"}
# The look whether the port is free on ::1, the CLI's REST client, the server listener and
# its local control socket, the listeners for phones, and the separate request for chai's
# latest release.
TRANSPORT = {
    "updates.py": {"httpx"},
    "local_address.py": {"socket"},
    "cli/client.py": {"httpx"},
    "cli/start.py": {"socket"},
    "web/background.py": {"socket"},
    "web/phone.py": {"socket"},
}


# What each folder may import from the others. The modules beside them are shared: they
# import no folder, except the entry points and the service composed of all areas.
FOLDERS = {
    "store": set(),
    "career": {"store"},
    "jobs": {"_vendor", "career", "store"},
    "street": {"career", "jobs", "store"},
    "assistant": {"career", "jobs"},
    "desk": {"assistant", "career", "jobs", "store"},
    "web": {"assistant", "career", "desk", "jobs", "store", "street"},
    "cli": {"assistant", "career", "desk", "jobs", "web"},
    "demo": {"career", "desk", "jobs"},
}
COMPOSED = {"__main__.py", "worker.py", "workspace.py"}


def modules(vendored=False):
    for path in sorted(PACKAGE.rglob("*.py")):
        name = path.relative_to(PACKAGE).as_posix()
        if vendored or not name.startswith("_vendor/"):
            yield name, ast.parse(path.read_text(), name)


def imports(name, tree):
    """Every imported module as a dotted name, relative imports resolved to ``chai``."""
    package = ["chai", *name.split("/")[:-1]]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = ".".join(package[: len(package) - node.level + 1] + ([base] if base else []))
            for alias in node.names:
                yield base, alias.name


def within(module, roots):
    return any(module == root or module.startswith(root + ".") for root in roots)


def test_folders_import_each_other_in_one_direction():
    """FOLDERS lists each folder after the ones it uses, so no cycle can form."""
    order = ["_vendor", *FOLDERS]
    assert all(order.index(used) < order.index(name) for name in FOLDERS for used in FOLDERS[name])
    found = set()
    for name, tree in modules():
        folder = name.split("/")[0]
        if name in COMPOSED:
            continue
        for module, member in imports(name, tree):
            used = f"{module}.{member}".removeprefix("chai.").split(".")[0]
            if (
                within(module, {"chai"})
                and used in {"_vendor", *FOLDERS} - {folder}
                and used not in FOLDERS.get(folder, set())
            ):
                found.add((name, used))
    assert found == set()


def test_services_never_import_the_interfaces_or_routing():
    bound = {"chai.web.interfaces", "chai.web.app", "chai.web.mcp_server", "chai.web.openapi"}
    found = []
    for name, tree in modules():
        if name in INTERFACES or name.startswith("web/interfaces/"):
            continue
        for module, member in imports(name, tree):
            # A streamed upload or download takes the request and returns a response type.
            web_type = module == "fastapi.responses" or (module, member) == ("fastapi", "Request")
            names = (module, f"{module}.{member}")
            if any(within(item, {"mcp", *bound}) for item in names) or (
                within(module, {"fastapi"}) and not web_type
            ):
                found.append((name, module, member))
    assert found == []


def runs_outside(name):
    """Whether module ``name`` is in RUNNER: listed, or inside a listed package."""
    return any(name == path or (path.endswith("/") and name.startswith(path)) for path in RUNNER)


def runtime_uses(name, tree):
    """The runtimes a module imports or spawns; a runner module and HELPER may import subprocess."""
    banned = RUNTIMES - {"subprocess"} if runs_outside(name) or name == HELPER else RUNTIMES
    found = []
    for module, member in imports(name, tree):
        # The detector and runner share process-group cleanup. test_cli pins the probes.
        if name == "assistant/process.py" and module == "subprocess" and member in PROCESS_IMPORTS:
            continue
        if (
            name == "web/installation.py"
            and module == "subprocess"
            and member in {"Popen", "run", "DEVNULL", "STDOUT", "SubprocessError"}
        ):
            continue
        # How a Mac tells its router. The test below pins the commands.
        if (
            name == "web/phone.py"
            and module == "subprocess"
            and member in {"run", "SubprocessError"}
        ):
            continue
        # The program that keeps the computer awake. The test below pins it.
        if (
            name == "web/awake.py"
            and module == "subprocess"
            and member in {"DEVNULL", "PIPE", "Popen", "SubprocessError", "TimeoutExpired", "run"}
        ):
            continue
        if within(module, banned):
            found.append((name, module))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr in SPAWNS
        ):
            found.append((name, "os." + node.attr))
    return found


def test_the_core_never_starts_a_model_browser_or_tex_runtime():
    """No module, vendored ones included, imports or spawns a runtime it may not."""
    assert [use for name, tree in modules(vendored=True) for use in runtime_uses(name, tree)] == []


def test_the_runner_starts_processes_and_no_other_runtime():
    """Its modules run their tools as processes, never a model or browser library."""
    tree = ast.parse(
        "import subprocess\nimport anthropic\nfrom playwright import sync_api\nos.system('x')"
    )
    for name in RUNNER:
        assert runtime_uses(name, tree) == [
            (name, "anthropic"),
            (name, "playwright"),
            (name, "os.system"),
        ]


def test_the_helper_starts_nothing_but_chai():
    """Both helpers run this Python with a fixed chai command, never an AI CLI."""
    tree = ast.parse((PACKAGE / HELPER).read_text())
    [programs] = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "RUNS"
    ]
    assert programs == {
        name: f"from chai.cli.{name} import main; main()"
        for name in ("answer", "cv", "write", "propose", "web")
    }
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func).startswith("subprocess.")
    ]
    assert [ast.unparse(call.args[0]) for call in calls] == [
        "[sys.executable, '-P', '-c', COMMAND, 'match', '--watch', '--helper']"
    ]
    readers = [
        (name, ast.unparse(node.func), [ast.unparse(arg) for arg in node.args])
        for name, tree in modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).startswith("asyncio.create_subprocess")
    ]
    assert readers == [
        (
            HELPER,
            "asyncio.create_subprocess_exec",
            [
                "sys.executable",
                "'-P'",
                "'-c'",
                "RUNS[name]",
            ],
        )
    ]


def test_installation_only_checks_git_and_starts_the_update_command():
    """The selected release never becomes a command argument."""
    tree = ast.parse((PACKAGE / "web/installation.py").read_text())
    assert sorted(
        (node.func.id, ast.unparse(node.args[0]))
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"Popen", "run"}
    ) == [
        (
            "Popen",
            "[sys.executable, '-P', '-c', 'from chai.cli.update import detached; detached()', str(fd)]",
        ),
        ("run", "['git', *args]"),
    ]


def test_the_phone_door_only_reads_the_network_tables_of_a_mac():
    """Both commands are fixed, and nothing from a request reaches them."""
    tree = ast.parse((PACKAGE / "web/phone.py").read_text())
    [call] = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "run"
    ]
    assert ast.unparse(call.args[0]) == "command"
    commands = [
        ast.literal_eval(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.List) and node.elts and ast.unparse(node).startswith("['/")
    ]
    assert commands == [
        ["/usr/sbin/netstat", "-rn", "-f", "inet"],
        ["/usr/sbin/arp", "-an"],
    ]


def test_keeping_the_computer_awake_starts_only_fixed_programs():
    """Nothing from a request or the workspace reaches the commands."""
    tree = ast.parse((PACKAGE / "web/awake.py").read_text())
    started = {
        node.func.id: ast.unparse(node.args[0])
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) in {"Popen", "run"}
    }
    assert started == {"Popen": "command()", "run": "['pmset', '-g', 'batt']"}
    [command] = [node for node in tree.body if getattr(node, "name", None) == "command"]
    assert not ast.unparse(command.args)
    returned = [node.value for node in ast.walk(command) if isinstance(node, ast.Return)]
    assert sorted(one.elts[0].value for one in returned) == ["caffeinate", "gnome-session-inhibit"]


def test_only_the_runner_imports_its_own_modules():
    """A service module importing one would run it inside the service process."""
    runner = {"chai." + name.removesuffix(".py").strip("/").replace("/", ".") for name in RUNNER}
    found = [
        (name, module)
        for name, tree in modules()
        if not runs_outside(name)
        for module, member in imports(name, tree)
        if within(module, runner) or within(f"{module}.{member}", runner)
    ]
    assert found == []


def test_only_designated_transports_build_http_clients():
    """Only the gate, release check and local CLI client may import httpx."""
    found = [
        (name, module)
        for name, tree in modules()
        if name not in GATE
        for module, _ in imports(name, tree)
        if within(module, HTTP_CLIENTS - TRANSPORT.get(name, set()))
    ]
    assert found == []


def test_local_sockets_only_listen_or_connect_over_unix():
    """The launcher reserves a listener, passes its descriptor and connects over AF_UNIX."""
    for name, tree in modules():
        if "socket" not in TRANSPORT.get(name, set()):
            continue
        for node in ast.walk(tree):
            # Keep socket calls identifiable by their qualified names.
            if isinstance(node, ast.ImportFrom):
                assert node.module != "socket", name
            if isinstance(node, ast.alias) and node.name == "socket":
                assert node.asname is None, name
            if not isinstance(node, ast.Call):
                continue
            function = ast.unparse(node.func)
            if name == "web/phone.py":
                assert not function.endswith(("connect", "connect_ex", "connection")), name
            if not function.startswith("socket.") or function in {
                "socket.create_server",
                "socket.if_nametoindex",
            }:
                continue
            assert function == "socket.socket", name
            assert (node.args and ast.unparse(node.args[0]) == "socket.AF_UNIX") or any(
                keyword.arg == "fileno" for keyword in node.keywords
            ), name
