"""One private, native request. No HTTP endpoint and no WebKit dispatch.

The native executable selects the adapter and private store. Each project
has its own link, credentials and scheduling settings. Requests never
select an adapter.
"""
import argparse
import fcntl
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sys

from overleaf_exchange import Exchange, ExchangeError, find, link, respect_retry
from overleaf_transport import OverleafTransport, TransportFailure, normalize_url, probe_git
from project_inputs import render_inputs
from project_folders import folder_request
from working_files import UnsupportedVolume, WorkingError, WorkingChanged
from project_paths import TEXT_SUFFIXES, TransportError, UnsafeProject, validate_paths
from project_store import Store, StaleVersion, _directory, _read, _write

DEMO = "https://git.overleaf.com/0123456789abcdef01234567"
OTHER = DEMO[:-1] + "8"


class Problem(Exception):
    def __init__(self, code):
        self.code = code


def pilot(directory, destination, token):
    return OverleafTransport(directory, destination, token)


def overleaf(directory, destination, token):
    return OverleafTransport(directory, destination, token)


def _check_store(store, factory):
    """Reserve the private live workspace before any lookup or network access."""
    with _directory(store.directory) as folder:
        # A simultaneous first launch in a different mode must not claim
        # the same empty directory between the check and creation of a cache.
        fcntl.flock(folder, fcntl.LOCK_EX)
        names = os.listdir(folder)
        if "PILOT" in names:
            raise Problem("disabled")
        if factory is overleaf:
            if not names:
                # Retain the original store marker for existing links.
                # Automatic sync requires opt-in on each individual link.
                _write(folder, "OVERLEAF", b"manual-v1")
            elif ("OVERLEAF" not in names or "DEMO" in names
                  or _read(folder, "OVERLEAF") != b"manual-v1"):
                raise Problem("disabled")
        elif "OVERLEAF" in names:
            raise Problem("disabled")
        elif factory is simulation and not names:
            # Older demo stores already contain their sample endpoints.
            _write(folder, "DEMO", b"offline-v1")


def _pilot_destination(store, message):
    """Pin one destination for this store, independent of project lifetime."""
    bind = message["op"] == "bindPilot"
    if bind and set(message) - {"op", "url", "id"}:
        raise Problem("invalid")
    with _directory(store.directory) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        if "OVERLEAF" in os.listdir(folder):
            raise Problem("disabled")
        try:
            raw = _read(folder, "PILOT")
        except FileNotFoundError:
            if not bind or os.listdir(folder):
                raise Problem("pilotProject") from None
            destination = normalize_url(message["url"])
            if destination in (DEMO, OTHER):
                raise Problem("pilotProject")
            _write(folder, "PILOT", destination.encode("ascii"))
            return destination
        destination = normalize_url(raw.decode("ascii"))
        if raw != destination.encode("ascii") or destination in (DEMO, OTHER):
            raise Problem("pilotProject")
        if "url" in message and normalize_url(message["url"]) != destination:
            raise Problem("pilotProject")
        if bind and "url" not in message:
            raise Problem("invalid")
        return destination


def demo_files(destination):
    title = b"Shared measurements" if destination == DEMO else b"Second manuscript"
    return {
        "main.tex": (b"\\documentclass{article}\r\n\\usepackage{todonotes}\r\n\\title{" + title +
                     b"}\r\n\\begin{document}\r\n\\maketitle\r\n\\input{chapters/a}\r\n"
                     b"\\newpage\r\n\\input{appendix/a}\r\n\\end{document}\r\n"),
        "chapters/a.tex": b"The energy was 12 units. The solution was blue.\\todo[inline]{Check units.}\r\n",
        "appendix/a.tex": b"Appendix with extra observations.\r\n",
        "notes/unused.dat": b"\0unchanged\xff",
    }


def simulation(directory, destination, token):
    # Never derive a file: transport URL from a manuscript or user input.
    from overleaf_test_git import Fixture, _Client
    if destination not in (DEMO, OTHER):
        raise Problem("demo")
    probe_git()
    if not (directory / "fixture-git").exists():
        Fixture(directory, "main", demo_files(destination))
    transport = _Client(directory / "fixture-git", "editor")
    transport.destination = destination
    return transport


@contextmanager
def channel(store, destination):
    # Serialize network/cache access across app launches. This lock is
    # independent of the manuscript writer, which must never wait on Git.
    component = "endpoint-" + normalize_url(destination).split("/")[-1]
    with _directory(store.directory) as parent:
        try:
            os.mkdir(component, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        with _directory(component, parent) as folder:
            try:
                fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Problem("busy") from None
            yield store.directory / component


def _open(store, message, factory):
    url = normalize_url(message["url"])
    with channel(store, url) as directory:
        existing = find(store, url)
        if existing:
            return Exchange(store, existing, live_schedule=factory is overleaf).status()
        if message["op"] == "lookup":
            # A new link will need Git. Let the Mac explain a missing
            # installation before asking for a token. Reopening stays local.
            if factory is overleaf:
                probe_git()
            return {"new": True}
        with respect_retry(store, url):
            transport = factory(directory, url, message["token"])
            if transport.destination != url:
                raise Problem("invalidHost")
            snapshot = transport.fetch()
        if transport.destination != url:
            raise Problem("invalidHost")
        files = snapshot.files
        if factory is pilot:
            from overleaf_pilot_fixture import seed_files
            if files != seed_files():
                raise Problem("pilotSeed")
        validate_paths(files)
        roots = sorted(p for p, data in files.items() if p.endswith(".tex") and
                       re.search(rb"(?m)^[ \t]*\\documentclass\b", data.removeprefix(b"\xef\xbb\xbf")))
        if not roots:
            roots = sorted(p for p in files if p.endswith(".tex"))
        if not roots:
            raise Problem("mainFile")
        approval = [url, snapshot.branch, snapshot.commit, snapshot.tree]
        if message["op"] == "inspect":
            return {"paths": sorted(files), "roots": roots, "approval": approval}
        # Two projects may have identical histories. Approval belongs to
        # the reviewed destination, branch and exact downloaded revision.
        if message.get("approval") != approval or message.get("trusted") is not True:
            raise Problem("trust")
        root = message.get("root")
        if root not in roots:
            raise Problem("mainFile")
        for name, data in render_inputs(files, root, root).items():
            if name.endswith(TEXT_SUFFIXES):
                data.decode("utf-8")
        pid = link(store, snapshot, url, root, trusted=True)
        return Exchange(store, pid, live_schedule=factory is overleaf).status()


def _projects(store):
    """List saved copies locally, without exposing drafts, sources or credentials."""
    with _directory(store.directory) as folder, os.scandir(folder) as entries:
        ids = [entry.name for entry in entries if re.fullmatch("[0-9a-f]{32}", entry.name)
               and entry.is_dir(follow_symlinks=False)]
    projects = []
    unavailable = 0
    for pid in ids:
        try:
            status = Exchange(store, pid).status()
            # Invalid display metadata in one copy must not break sorting
            # or decoding of the remaining rows in the native picker.
            timestamp = status["lastSuccess"]
            if (not isinstance(status["root"], str)
                    or timestamp is not None and type(timestamp) is not int):
                raise ValueError("Invalid saved project details")
        except ExchangeError as error:
            if error.code != "unlinked":  # Local-only or interrupted import.
                unavailable += 1
            continue
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            unavailable += 1
            continue
        projects.append({key: status[key] for key in
                         ("id", "destination", "root", "connected", "pending", "lastSuccess")})
    projects.sort(key=lambda p: (not p["connected"], -(p["lastSuccess"] or 0), p["root"], p["id"]))
    result = {"projects": projects}
    if unavailable:
        result["unavailable"] = unavailable
    return result


def dispatch(store, message, factory):
    op = message["op"]
    background = message.get("background", False)
    if type(background) is not bool:
        raise Problem("invalid")
    if background and (factory not in (simulation, overleaf) or op not in ("sync", "apply")):
        raise Problem("disabled")
    if factory is pilot or factory is overleaf:
        if op in ("sampleChapter", "sampleChange"):
            raise Problem("disabled")
        if (factory is pilot or op != "configure") and ("automatic" in message or "intervalMinutes" in message):
            raise Problem("disabled")
    if factory is pilot:
        destination = _pilot_destination(store, message)
        if op == "bindPilot":
            return {"bound": True}
    elif op == "bindPilot":
        raise Problem("disabled")
    else:
        _check_store(store, factory)
    if op == "projects":
        if factory is pilot:
            raise Problem("disabled")
        return _projects(store)
    if op in ("inspect", "connect", "lookup"):
        return _open(store, message, factory)
    pid = message.get("id")
    if not isinstance(pid, str) or not re.fullmatch("[0-9a-f]{32}", pid):
        raise Problem("unlinked")
    exchange = Exchange(store, pid, live_schedule=factory is overleaf)
    if op in ("folder", "relocate", "adopt") and factory in (overleaf, simulation):
        return folder_request(exchange, message)
    if factory is pilot and exchange.status()["destination"] != destination:
        raise Problem("pilotProject")
    if op == "status":
        return exchange.status()
    if op == "configure":
        options = {k: message[k] for k in ("paused", "allowPush", "disconnect",
                                          "automatic", "intervalMinutes") if k in message}
        # The first automatic send prompt can grant both approvals in one
        # transaction. Invalid settings must never leave send access enabled.
        first_send = (options.keys() == {"automatic", "intervalMinutes", "allowPush"}
                      and options["automatic"] is True and options["allowPush"] is True)
        if len(options) != 1 and options.keys() != {"automatic", "intervalMinutes"} and not first_send:
            raise Problem("invalid")
        if any(type(v) is not (int if k == "intervalMinutes" else bool) for k, v in options.items()):
            raise Problem("invalid")
        return exchange.configure(**options)
    if op == "resolve":
        return exchange.resolve(message["reviewID"], message["choices"])
    if op == "review":
        return exchange.review()
    if factory is simulation and op in ("sampleChapter", "sampleChange"):
        from overleaf_test_git import _Client
        status = exchange.status()
        url = status["destination"]
        if not status["connected"] or url not in (DEMO, OTHER):
            raise Problem("disconnected")
        probe_git()
        with channel(store, url) as directory:
            peer = _Client(directory / "fixture-git", "browser")
            remote = peer.fetch()
            name = "chapters/a.tex"
            if op == "sampleChapter":
                return {"commit": remote.commit, "source": remote.files[name].decode()}
            if message.get("commit") != remote.commit:
                raise Problem("stale")
            peer.push(peer.prepare(remote, {**remote.files, name: message["source"].encode()}))
            return {"saved": True}
    if op == "apply":
        from project_worker import request
        before = store.read(pid)
        result = exchange.apply(message.get("version"), message.get("ticket"),
                                trusted=not background and message.get("trusted") is True,
                                background=background)
        if result["generation"] != before.generation:
            result["editor"] = request(store, pid, {"op": "open"})
            if result["editor"]["version"] != result["version"]:
                raise Problem("reload")
        return result
    if op == "sync":
        status = exchange.status()
        if not status["connected"] or status["paused"]:
            raise Problem("paused" if status["connected"] else "disconnected")
        if background and not status["automatic"]:
            raise Problem("disabled")
        url = normalize_url(message.get("url"))
        if url != status["destination"]:
            raise Problem("invalidHost")
        with channel(store, url) as directory:
            return exchange.stage_with(lambda: factory(directory, url, message.get("token")),
                                       background=background, version=message.get("version"))
    raise Problem("invalid")


def response(store, message, factory):
    """Never forward subprocess diagnostics, a URL, or a raw exception."""
    try:
        return dispatch(store, message, factory)
    except (TransportFailure, ExchangeError, Problem) as exc:
        if isinstance(exc, TransportFailure) and exc.retry_after is not None:
            return {"error": exc.code, "retryAfter": exc.retry_after}
        return {"error": exc.code}
    except StaleVersion:
        return {"error": "stale"}
    except WorkingChanged:
        return {"error": "external"}
    except UnsupportedVolume:
        return {"error": "volume"}
    except WorkingError:
        return {"error": "folder"}
    except UnsafeProject as exc:
        # Validation errors may identify an unsupported relative path. Keep
        # arbitrary diagnostic strings out, including any submitted credential.
        detail = str(exc)
        if (detail.startswith(("Unsupported path ", "Colliding file or directory at ",
                               "Unsupported render input ", "Multiple images match "))
                and (not message.get("token") or message["token"] not in detail)):
            return {"error": "unsupported", "detail": detail[:300]}
        return {"error": "unsupported"}
    except UnicodeError:
        return {"error": "encoding"}
    except TransportError:
        return {"error": "git"}
    except Exception:
        return {"error": "failed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--store", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--overleaf", dest="factory", action="store_const", const=overleaf)
    # The signed app omits development fixtures. Reject their modes before
    # reading a request, creating a store or contacting a destination.
    if Path(__file__).with_name("overleaf_test_git.py").is_file():
        modes.add_argument("--simulate", dest="factory", action="store_const", const=simulation)
    if Path(__file__).with_name("overleaf_pilot_fixture.py").is_file():
        modes.add_argument("--pilot", dest="factory", action="store_const", const=pilot)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        message = json.load(sys.stdin.buffer)
        result = response(Store(args.store), message, args.factory)
    except Exception:
        result = {"error": "failed"}
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
