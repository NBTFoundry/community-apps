#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Scans each changed application's source, at its pinned commit, for direct
access to the car: the diagnostic gateway, the in-car network, raw sockets.

    scan_sources.py --work DIR [--overrides FILE] [--summary FILE] [--annotate] MATRIX

MATRIX is check_entries.py's JSON list (app, repository, commit, sdk, build),
or @file. Each commit is fetched into a bare repository under --work (git
fetch --depth 1) and read from git: no checkout, no build, nothing of it runs.
Submodules are listed, not scanned.

An application reaches the car only through NBT Manager's bridges, the sockets
the manager hands it, so its package's permissions cover what it can do. Its
own connection to the gateway (HSFZ, DoIP) would not be covered.

Fail: a gateway or in-car port or address, the gateway's address file, lease
or link, raw sockets; an sdk (or sdk-x86) commit that is not on NBTFoundry/sdk's main.
Warn (for the review): sockets, broadcast, addresses, programs started,
libraries loaded, system paths, downloads, binaries. A Fail in a comment, a
data table (fonts) or documentation is a warning, unless code includes the
document, the entry's build command names it or a code file links to it.

Exits 1 when an application has a Fail that no override lifts: an entry
"<owner>/<name>@<commit>": "<reason>" under "overrides" in --overrides, which
the check reads from main, so only a maintainer's commit can add one. The
markdown report goes to --summary (appended), else to stdout; --annotate prints
GitHub annotations on each apps/<id>.json."""

import argparse
import bisect
import json
import os
import posixpath
import re
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
SDK = "NBTFoundry/sdk"
OVERRIDE_KEY = re.compile(r"([A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100})@([0-9a-f]{40})\Z")
MAX_BLOB = 4 << 20
ROWS_PER_FILE_RULE = 3
ROWS_PER_APP = 150
TABLE_NUMBERS = 8
TABLE_ROW = 3

FAIL, WARN = "Fail", "Warn"

# File kinds: "c" code that runs on the car (C family and other compiled
# languages), "py" Python, "build" build files and shell, "config" data the
# build or the package reads, "doc" not scanned (unless code includes it),
# "other" any other text.
C_EXT = {".c", ".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp", ".hxx", ".h++", ".inl", ".ipp",
         ".tcc", ".tpp", ".m", ".mm", ".rs", ".go", ".zig", ".swift", ".java", ".kt", ".cs", ".d",
         ".nim", ".js", ".mjs", ".cjs", ".ts", ".lua", ".inc", ".def"}
PY_EXT = {".py", ".pyw"}
BUILD_EXT = {".sh", ".bash", ".ksh", ".zsh", ".mk", ".mak", ".cmake", ".bzl", ".ninja", ".pl", ".rb"}
BUILD_NAMES = {"cmakelists.txt", "meson.build", "build", "build.bazel", "sconstruct", "sconscript",
               "justfile"}
BUILD_STEMS = {"makefile", "gnumakefile", "dockerfile"}
CONFIG_EXT = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml", ".args", ".policy",
              ".ref", ".plist", ".properties", ".env", ".in", ".ld"}
DOC_EXT = {".md", ".markdown", ".rst", ".txt", ".adoc", ".html", ".htm", ".pdf", ".org", ".tex",
           ".svg", ".csv"}
DOC_STEMS = {"license", "licence", "copying", "notice", "authors", "changelog", "changes", "readme",
             "contributing", "contributors", "news", "history", "credits", "patents", "todo"}
INCLUDE = re.compile(r'^[ \t]*#[ \t]*(?:include|import|embed)[ \t]*[<"]([^>"\n]+)[>"]|\.incbin[ \t]+"([^"\n]+)"',
                     re.M)


def kind_of(path, data):
    name = path.rsplit("/", 1)[-1]
    lower = name.lower()
    stem = lower.split(".", 1)[0]
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if suffix == ".S" or suffix.lower() in C_EXT:
        return "c"
    if suffix.lower() in PY_EXT:
        return "py"
    if lower in BUILD_NAMES or stem in BUILD_STEMS or suffix.lower() in BUILD_EXT:
        return "build"
    if data.startswith(b"#!"):
        return "py" if b"python" in data[:80] else "build"
    if suffix.lower() in DOC_EXT or stem in DOC_STEMS:
        return "doc"
    if suffix.lower() in CONFIG_EXT:
        return "config"
    return "other"


# Comments and strings, so a word in a comment is not code and a path is only
# read in a string. A mistake here only moves a finding between Fail and Warn.
C_LEX = re.compile(r'(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))'
                   r'|(?P<string>(?<![\w])(?:u8|u|U|L)?R"(?P<delim>[^()\\\s"]{0,16})\(.*?\)(?P=delim)"'
                   r'|"(?:\\.|[^"\\\n])*(?:"|$)|(?:(?<=u8)|(?<![0-9a-fA-F]))\'(?:\\.|[^\'\\\n])*(?:\'|$))',
                   re.S | re.M)
PY_LEX = re.compile(r'(?P<comment>#[^\n]*)'
                    r'|(?P<string>"""(?:\\.|.)*?(?:"""|\Z)|\'\'\'(?:\\.|.)*?(?:\'\'\'|\Z)'
                    r'|"(?:\\.|[^"\\\n])*(?:"|$)|\'(?:\\.|[^\'\\\n])*(?:\'|$))',
                    re.S | re.M)
HASH_LEX = re.compile(r"(?P<comment>(?:^|(?<=\s))#[^\n]*)", re.M)
LEXERS = {"c": C_LEX, "py": PY_LEX, "build": HASH_LEX}
CODE, COMMENT, STRING = "code", "comment", "string"


class Text:
    """A file's text: line numbers, comments and strings, data-table lines."""

    def __init__(self, data, kind):
        self.text = data.decode("latin-1")
        self.lines = [m.start() for m in re.finditer(r"\n", self.text)]
        self.starts, self.spans = [], []
        lexer = LEXERS.get(kind)
        if lexer:
            for m in lexer.finditer(self.text):
                if m.end() > m.start():
                    self.starts.append(m.start())
                    self.spans.append((m.end(), COMMENT if m.group("comment") is not None else STRING))
        self.tables = {}

    def line(self, pos):
        return bisect.bisect_left(self.lines, pos) + 1

    def region(self, pos):
        i = bisect.bisect_right(self.starts, pos) - 1
        if i >= 0 and pos < self.spans[i][0]:
            return self.spans[i][1]
        return CODE

    def line_text(self, line):
        start = self.lines[line - 2] + 1 if line > 1 else 0
        end = self.lines[line - 1] if line - 1 < len(self.lines) else len(self.text)
        return self.text[start:end]

    def numbers(self, line):
        if line not in self.tables:
            self.tables[line] = len(NUMBER.findall(self.line_text(line))) if 0 < line <= len(self.lines) + 1 else 0
        return self.tables[line]

    def table(self, line):
        """A line of a font, an image or a lookup table: many numbers, or a few
        with a few more on the line before or after."""
        count = self.numbers(line)
        return count >= TABLE_NUMBERS or (count >= TABLE_ROW and max(self.numbers(line - 1),
                                                                     self.numbers(line + 1)) >= TABLE_ROW)


NUMBER = re.compile(r"(?<![\w.])(?:0[xX][0-9a-fA-F]+|\d+)[uUlLfF]{0,3}(?![\w.])")
IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w])(?!\.\d)")
NUM_END = r"[uUlL]{0,3}(?![\w.])"
# The decimal ports, their hex values, and the same bytes swapped (a port
# written already in network order on a little-endian processor).
PORTS = {6801: "HSFZ", 6811: "HSFZ discovery", 13400: "DoIP", 30490: "SOME/IP",
         42861: "NBT Manager's gateway lease"}
SWAPPED = {f"{((p & 0xff) << 8) | (p >> 8):04x}": p for p in PORTS}


def car_address(octets):
    a, b, c, d = octets
    return ((a, b) in ((169, 254), (160, 48)) or (a, b, c) == (192, 168, 16)
            or (a, b, c, d) == (239, 192, 255, 251))


class Rule:
    def __init__(self, rule_id, level, text, pattern, kinds, regions, flags=0, check=None):
        self.id, self.level, self.text = rule_id, level, text
        self.pattern = re.compile(pattern, flags)
        self.kinds, self.regions, self.check = kinds, regions, check


ALL = {"c", "py", "build", "config", "other"}
CODE_ONLY = {CODE}
CODE_STRING = {CODE, STRING}
STRING_ONLY = {STRING}
EVERYWHERE = {CODE, STRING, COMMENT}
# A call of the C library: not a method, not std::bind; ::connect and
# std::system are.
PREFIX = r"(?<![\w.>:$])(?:::\s*)?"
STD_PREFIX = r"(?<![\w.>:$])(?:std\s*::\s*|::\s*)?"
RULES = [
    # Fail: the car itself. In a comment or a data table, a warning.
    Rule("gateway-port", FAIL,
         "gateway or in-car service port: HSFZ 6801/6811, DoIP 13400, SOME/IP 30490, the manager's lease 42861",
         r"(?<![\w.])(?:" + "|".join(map(str, PORTS)) + r")" + NUM_END
         + r"|(?<![\w.])0[xX]0*(?:" + "|".join(f"{p:x}" for p in PORTS) + "|" + "|".join(SWAPPED) + r")" + NUM_END,
         ALL, EVERYWHERE, re.I),
    Rule("car-address", FAIL,
         "in-car address: 169.254/16 (the gateway link), 160.48/16 (car Ethernet), 192.168.16/24 (ENET), SOME/IP",
         IPV4.pattern + r"|(?<![\w.])0[xX](?:(?:a9fe|a030)[0-9a-f]{4}|c0a810[0-9a-f]{2}|[0-9a-f]{4}fea9)" + NUM_END
         + r"|(?<![\w.])(?:169\s*,\s*254|160\s*,\s*48|192\s*,\s*168\s*,\s*16)\s*,",
         ALL, EVERYWHERE, re.I,
         check=lambda m: m.group(1) is None or (
             all(int(g) <= 255 for g in m.groups()[:4]) and car_address(tuple(int(g) for g in m.groups()[:4])))),
    Rule("gateway-file", FAIL,
         "the gateway's address file, lease or link: gateway-ip.txt, diag-gateway, diag.lock, dwc0",
         r"gateway-ip\.txt|(?<![\w-])diag-gateway(?![\w-])|(?<![\w])diag\.lock(?![\w])|(?<![\w])dwc0(?![\w])",
         ALL, EVERYWHERE, re.I),
    Rule("raw-socket", FAIL, "raw network or CAN access: SOCK_RAW, AF_PACKET, BPF, CAN sockets",
         r"(?<![\w])(?:SOCK_RAW|[AP]F_PACKET|[AP]F_CAN|CAN_RAW|CAN_ISOTP|CAN_BCM)(?![\w])|/dev/bpf|/dev/can",
         ALL, EVERYWHERE),
    # Warn: listed for the review.
    Rule("protocol-name", WARN, "names a gateway protocol: HSFZ, DoIP (the diag bridge's own words)",
         r"hsfz|(?<![a-z])doip", ALL, CODE_STRING, re.I),
    Rule("socket", WARN, "opens a socket", PREFIX + r"socket\s*\(", {"c"}, CODE_ONLY),
    Rule("connect", WARN, "connects a socket", PREFIX + r"connect\s*\(", {"c"}, CODE_ONLY),
    Rule("listen", WARN, "binds or listens", PREFIX + r"(?:bind|listen)\s*\(", {"c"}, CODE_ONLY),
    Rule("datagram", WARN, "sends or receives datagrams", PREFIX + r"(?:sendto|recvfrom)\s*\(", {"c"}, CODE_ONLY),
    Rule("broadcast", WARN, "broadcast, multicast or a chosen interface",
         r"(?<![\w])(?:SO_BROADCAST|SO_BINDTODEVICE|IP_ADD_MEMBERSHIP|IP_MULTICAST_\w+|IP_BOUND_IF)(?![\w])",
         {"c"}, CODE_STRING),
    Rule("address-lookup", WARN, "looks up or parses network addresses",
         PREFIX + r"(?:getaddrinfo|gethostbyname2?|gethostbyaddr|inet_addr|inet_aton|inet_pton|getifaddrs)\s*\(",
         {"c"}, CODE_ONLY),
    Rule("ip-address", WARN, "hard-coded IP address", IPV4.pattern, ALL, STRING_ONLY,
         check=lambda m: all(int(g) <= 255 for g in m.groups())
         and not car_address(tuple(int(g) for g in m.groups()))),
    Rule("process", WARN, "starts a program: system, popen, exec, fork, spawn",
         STD_PREFIX + r"(?:system|popen|exec[lv]p?e?|execvpe|fexecve|v?fork|posix_spawnp?|spawn[lv]?p?e?)\s*\(",
         {"c"}, CODE_ONLY),
    Rule("dlopen", WARN, "loads native code at run time", PREFIX + r"dlopen\s*\(", {"c"}, CODE_ONLY),
    Rule("system-path", WARN, "absolute path outside the app's folders (does it write there?)",
         r'(?<=["\'])/(?!dev/(?:null|zero|u?random|tty|stdin|stdout|stderr)\b)'
         r'(?:etc|var|opt|fs|dev|proc|net|tmp|mnt|pps|usr|bin|sbin|lib|hbsystem|base|ifs|lib64)(?=[/"\'])'
         r'[^"\'\n]{0,80}',
         {"c"}, STRING_ONLY),
    Rule("download", WARN, "downloads code or data: curl, wget, git clone, FetchContent",
         r"(?<![\w-])(?:curl|wget)(?![\w-])|\bgit\s+(?:clone|fetch|pull)\b"
         r"|\b(?:FetchContent_Declare|ExternalProject_Add|urlopen|urlretrieve|requests\.get)\b",
         ALL, CODE_STRING, re.I),
]


CAR_RULES = {rule.id for rule in RULES if rule.level == FAIL}


def blob_findings(path, data, kind=None):
    """Findings in one file: (level, rule id, rule text, line, excerpt, note)."""
    if data.startswith(b"\x7fELF") or data.startswith(b"!<arch>\n"):
        return [(WARN, "binary", "prebuilt binary, not reviewable", 0, "", "")]
    kind = kind or kind_of(path, data)
    if b"\0" in data[:8192]:
        return []
    if data.startswith(b"version https://git-lfs.github.com/spec/"):
        return [(WARN, "lfs", "file in Git LFS, not scanned", 0, "", "")] if kind in ("c", "py", "build") else []
    text = Text(data, kind)
    found, tables = [], {}
    for rule in RULES:
        if kind not in rule.kinds and not (kind == "doc" and rule.level == FAIL):
            continue
        regions = rule.regions
        if STRING in regions and kind not in ("c", "py"):
            regions = regions | {CODE}  # strings are not told apart there
        for m in rule.pattern.finditer(text.text):
            if rule.check and not rule.check(m):
                continue
            region = text.region(m.start())
            if region not in regions:
                continue
            line = text.line(m.start())
            level, note = rule.level, ""
            if level == FAIL and kind == "doc":
                level, note = WARN, "in documentation"
            elif level == FAIL and region == COMMENT:
                level, note = WARN, "in a comment"
            elif level == FAIL and text.table(line):
                tables.setdefault(rule.id, [rule.text, line, 0])[2] += 1
                continue
            found.append((level, rule.id, rule.text, line, m.group(0), note))
    for rule_id, (rule_text, line, count) in tables.items():
        found.append((WARN, rule_id, rule_text, line, "", f"{count} in data-table lines (fonts, images)"))
    return found


def includes(data):
    """Base names of the files a C file includes or embeds."""
    return {(a or b).rsplit("/", 1)[-1] for a, b in INCLUDE.findall(data.decode("latin-1"))}


def submodules(gitmodules):
    """{path: url} from a .gitmodules file."""
    out, path, url = {}, None, None
    for raw in gitmodules.decode("utf-8", "replace").splitlines() + ["[end"]:
        line = raw.strip()
        if line.startswith("["):
            if path:
                out[path] = url or ""
            path = url = None
        elif "=" in line:
            key, _, value = line.partition("=")
            key, value = key.strip().lower(), value.strip().strip('"')
            if key == "path":
                path = value
            elif key == "url":
                url = value
    return out


def url_owner(url):
    m = re.match(r"(?:https?://|ssh://git@|git@|git://)github\.com[/:]([^/]+)/", url)
    return m.group(1).lower() if m else None


def scan_tree(repository, files, gitlinks, symlinks=None, build=""):
    """files: (path, size, data, None when too large); gitlinks: {path: commit};
    symlinks: {path: target}; build: the entry's build command. Returns
    (findings, files scanned, submodules)."""
    findings, scanned, included, docs, gitmodules = [], 0, set(), [], b""
    code = set()  # what a code file links to is code
    for link, target in (symlinks or {}).items():
        if kind_of(link, b"") == "c" and not target.startswith("/"):
            code.add(posixpath.normpath(posixpath.join(posixpath.dirname(link), target)))

    def add(path, data, kind):
        for level, rule_id, text, line, excerpt, note in blob_findings(path, data, kind):
            findings.append((level, rule_id, text, path, line, excerpt, note))

    for path, size, data in files:
        if data is None:
            if path in code or kind_of(path, b"") in ("c", "py", "build"):
                findings.append((WARN, "large", f"file over {MAX_BLOB >> 20} MiB, not scanned", path, 0, "", ""))
            continue
        if path == ".gitmodules":
            gitmodules = data
        kind = "c" if path in code else kind_of(path, data)
        if kind == "doc":
            docs.append((path, data))
            continue
        if kind == "c":
            included |= includes(data)
        scanned += 1
        add(path, data, kind)
    for path, data in docs:  # documentation that code includes or the build command names is code
        name = path.rsplit("/", 1)[-1]
        named = re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", build)
        scanned += 1
        add(path, data, "c" if name in included or named else "doc")
    urls = submodules(gitmodules)
    owner = repository.split("/")[0].lower()
    subs = []
    for path, commit in sorted(gitlinks.items()):
        url = urls.get(path, "")
        subs.append((path, url, commit))
        if url_owner(url) in (None, owner):
            findings.append((WARN, "submodule", "submodule of the author's own account or outside GitHub, not scanned",
                             path, 0, url, ""))
    return findings, scanned, subs


GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_LFS_SKIP_SMUDGE": "1"}


def git(repo, *args, timeout=600):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, timeout=timeout,
                          env={**os.environ, **GIT_ENV}).stdout


def fetch(work, repository, commit):
    """A bare repository under work holding the commit (fetched once)."""
    repo = work / (repository.replace("/", "__") + ".git")
    if not repo.is_dir():
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "--bare")
    try:
        git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
    except subprocess.CalledProcessError:
        git(repo, "fetch", "-q", "--depth", "1", "--no-tags", f"https://github.com/{repository}", commit)
    return repo


def sdk_on_main(work, commit):
    """Whether the SDK commit is on NBTFoundry/sdk's main. GitHub serves a
    fork's commits from the parent repository too, so a pin to a commit of a
    fork of the SDK would build code nobody reviewed into the package."""
    repo = work / "NBTFoundry__sdk-history.git"
    if not repo.is_dir():
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "--bare")
    if not (repo / "fetched").exists():
        git(repo, "fetch", "-q", "--filter=tree:0", "--no-tags", f"https://github.com/{SDK}",
            "+refs/heads/main:refs/heads/main")
        (repo / "fetched").touch()
    try:
        git(repo, "merge-base", "--is-ancestor", commit, "refs/heads/main")
        return True
    except subprocess.CalledProcessError:
        return False


def blob_stream(repo, blobs):
    """The contents of blobs [(path, size, sha)], in order, from git cat-file."""
    process = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, env={**os.environ, **GIT_ENV})
    request = "".join(f"{sha}\n" for _, _, sha in blobs).encode()
    writer = threading.Thread(target=lambda: (process.stdin.write(request), process.stdin.close()))
    writer.start()
    try:
        for path, _, _ in blobs:
            header = process.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise ValueError(f"git cat-file: {path} unreadable")
            data = process.stdout.read(int(header[2]))
            process.stdout.read(1)
            yield data
    finally:
        writer.join()
        process.stdout.close()
        process.wait()


def read_commit(repo, commit):
    """(files, gitlinks, symlinks) of the commit, read from git's objects
    only; files is a generator of (path, size, data or None when too large)."""
    blobs, links, gitlinks = [], [], {}
    for entry in filter(None, git(repo, "ls-tree", "-r", "-z", "-l", "--full-tree", commit).split(b"\0")):
        meta, _, path = entry.partition(b"\t")
        mode, kind, sha, size = meta.split()
        path = path.decode("utf-8", "replace")
        if kind == b"commit":
            gitlinks[path] = sha.decode()
        elif kind == b"blob":
            (links if mode == b"120000" else blobs).append((path, int(size), sha.decode()))
    symlinks = {path: data.decode("utf-8", "replace")
                for (path, _, _), data in zip(links, blob_stream(repo, links))}

    def files():
        wanted = [blob for blob in blobs if blob[1] <= MAX_BLOB]
        for (path, size, _), data in zip(wanted, blob_stream(repo, wanted)):
            yield path, size, data
        for path, size, _ in blobs:
            if size > MAX_BLOB:
                yield path, size, None

    return files(), gitlinks, symlinks


def load_overrides(path):
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    overrides = data.get("overrides", {}) if isinstance(data, dict) else None
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be an object")
    out = {}
    for key, reason in overrides.items():
        m = OVERRIDE_KEY.fullmatch(key)
        if not m or not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"override {key!r}: owner/name@<40-digit commit> and a reason")
        out[f"{m.group(1).lower()}@{m.group(2)}"] = reason.strip()
    return out


def clean(text, limit=80):
    text = "".join(c if " " <= c < "\x7f" else "?" for c in str(text))
    return text if len(text) <= limit else text[:limit - 1] + "…"


def md(text, limit=80):
    text = clean(text, limit).replace("\\", "\\\\").replace("`", "'").replace("<", "&lt;")
    for c in "|[]*_":
        text = text.replace(c, "\\" + c)
    return text


def code(text, limit=80):
    """A code span: its text is literal, but for a table's pipes."""
    return "`" + clean(text, limit).replace("`", "'").replace("|", "\\|") + "`"


def annotation_value(text):
    return clean(text, 4000).replace("%", "%25")


def report(app, repository, commit, findings, scanned, subs, override, error=None):
    """Markdown for one application."""
    fails = [f for f in findings if f[0] == FAIL]
    warns = [f for f in findings if f[0] == WARN]
    if error:
        verdict = f"**Fail**: not scanned ({md(error, 200)})"
    elif fails and override:
        verdict = f"**Fail lifted by a maintainer**: {md(override, 200)}"
    elif fails:
        verdict = "**Fail**: " + " and ".join(
            reason for reason, ids in (("talks to the car without NBT Manager's bridges", CAR_RULES),
                                       (f"builds an SDK commit that is not on {SDK}'s main", {"sdk-pin"}))
            if any(f[1] in ids for f in fails))
    else:
        verdict = "no Fail"
    source = (f"[{repository}@{commit[:12]}](https://github.com/{repository}/tree/{commit})"
              if REPO.fullmatch(repository) and COMMIT.fullmatch(commit) else code(f"{repository}@{commit}", 160))
    lines = [f"### {md(app)}: {verdict}", "",
             f"{source}: {scanned} files scanned, {len(fails)} Fail, {len(warns)} Warn", ""]
    if subs:
        lines.append("Submodules (not scanned): " + ", ".join(
            f"{code(path)} {md(url, 100) or '(no url)'} {commit_[:12]}" for path, url, commit_ in subs))
        lines.append("")
    rows, shown, per = [], 0, {}
    for level, rule_id, text, path, line, excerpt, note in sorted(
            findings, key=lambda f: (f[0] != FAIL, f[3], f[4], f[1])):
        key = (level, rule_id, path)
        per[key] = per.get(key, 0) + 1
        if per[key] > ROWS_PER_FILE_RULE:
            continue
        shown += 1
        if shown > ROWS_PER_APP:
            continue
        quoted = urllib.parse.quote(path)
        where = (f"[{md(path, 100)}:{line}](https://github.com/{repository}/blob/{commit}/{quoted}#L{line})"
                 if line else code(path, 100))
        found = code(excerpt, 60) if excerpt else ""
        rows.append(f"| {level} | {rule_id} | {where} | {found} {md(note)} |")
    hidden = sum(count - ROWS_PER_FILE_RULE for count in per.values() if count > ROWS_PER_FILE_RULE)
    if rows:
        lines += ["| | Rule | Where | Found |", "| --- | --- | --- | --- |", *rows[:ROWS_PER_APP], ""]
        lines += ["Rules: " + "; ".join(f"**{rule_id}** {md(text, 160)}" for rule_id, text in
                                         sorted({(f[1], f[2]) for f in findings})), ""]
    if hidden or shown > ROWS_PER_APP:
        lines += [f"{hidden + max(0, shown - ROWS_PER_APP)} more not listed "
                  f"(at most {ROWS_PER_FILE_RULE} per rule and file, {ROWS_PER_APP} per application).", ""]
    return "\n".join(lines) + "\n"


def entry_line(app):
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", app):
        return 1
    try:
        for number, line in enumerate((ROOT / "apps" / f"{app}.json").read_text(encoding="utf-8").splitlines(), 1):
            if '"commit"' in line:
                return number
    except OSError:
        pass
    return 1


def annotate(app, findings, override, error):
    fails = [f for f in findings if f[0] == FAIL]
    warns = [f for f in findings if f[0] == WARN]
    where = f"file=apps/{app}.json,line={entry_line(app)},title=Source scan"
    if error:
        print(f"::error {where}::{annotation_value(f'{app}: not scanned ({error})')}")
        return
    if fails:
        first = "; ".join(f"{f[3]}:{f[4]} {f[1]}" if f[4] else f"{f[3]} {f[1]}" for f in fails[:5])
        rules = ", ".join(sorted({f[1] for f in fails}))
        text = f"{app}: {len(fails)} Fail ({rules}), e.g. {first}. See the job summary."
        if override:
            print(f"::warning {where}::{annotation_value(f'Lifted by a maintainer ({override}): {text}')}")
        else:
            print(f"::error {where}::{annotation_value(text)}")
    if warns:
        rules = ", ".join(sorted({f[1] for f in warns}))
        print(f"::warning {where}::{annotation_value(f'{app}: {len(warns)} Warn for the review ({rules}). See the job summary.')}")


FOOTER = """**Fail**: the application talks to the car's diagnostic gateway or in-car network itself, \
so the permissions its owner approves do not cover it (applications reach the car only through NBT Manager's \
bridges), or it builds an SDK commit that is not on NBTFoundry/sdk's main. A maintainer who has read the code \
can lift a Fail for that exact commit in `review/scan-overrides.json` on main, then re-run the check. \
**Warn**: listed for the review; check each against the package's permissions. The scan reads the source; \
it does not replace reading it.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("matrix", help="check_entries.py's JSON list, or @file")
    parser.add_argument("--work", type=Path, required=True, help="folder for the fetched repositories")
    parser.add_argument("--overrides", type=Path)
    parser.add_argument("--summary", type=Path, help="append the markdown report here")
    parser.add_argument("--annotate", action="store_true")
    args = parser.parse_args()
    matrix = args.matrix
    if matrix.startswith("@"):
        matrix = Path(matrix[1:]).read_text(encoding="utf-8")
    items = json.loads(matrix)
    try:
        overrides = load_overrides(args.overrides)
    except (OSError, ValueError) as error:
        print(f"::error title=Source scan::overrides: {annotation_value(error)}" if args.annotate
              else f"overrides: {error}", file=sys.stdout if args.annotate else sys.stderr)
        return 2
    parts, failed, done = ["## Source scan\n"], False, {}
    if not items:
        parts.append("No application changed.\n")
    for item in items:
        app, repository, commit = str(item.get("app")), str(item.get("repository")), str(item.get("commit"))
        sdk = str(item.get("sdk", ""))
        # The NBT's (x86) package may build against an SDK commit of its own.
        sdk_x86 = str(item.get("sdk-x86") or "")
        sdks = [sdk] + ([sdk_x86] if sdk_x86 and sdk_x86 != sdk else [])
        override = overrides.get(f"{repository.lower()}@{commit}")
        findings, scanned, subs, error = [], 0, [], None
        if not REPO.fullmatch(repository) or not COMMIT.fullmatch(commit) or any(
                one and not COMMIT.fullmatch(one) for one in sdks):
            error = "repository or commit malformed"
        else:
            try:
                key = f"{repository.lower()}@{commit}"
                if key not in done:
                    done[key] = scan_tree(repository, *read_commit(fetch(args.work, repository, commit), commit),
                                          build=str(item.get("build", "")))
                findings, scanned, subs = done[key]
                for one in sdks:
                    if one and not sdk_on_main(args.work, one):
                        findings = findings + [(FAIL, "sdk-pin", f"the sdk commit is not on {SDK}'s main",
                                                f"apps/{app}.json", 0, one, "")]
            except (OSError, subprocess.SubprocessError, ValueError) as caught:
                stderr = getattr(caught, "stderr", b"") or b""
                error = (stderr.decode("utf-8", "replace").strip().splitlines() or [str(caught)])[-1]
        failed |= bool(error) or (any(f[0] == FAIL for f in findings) and not override)
        parts.append(report(app, repository, commit, findings, scanned, subs, override, error))
        if args.annotate:
            annotate(app, findings, override, error)
    parts.append(FOOTER)
    text = "\n".join(parts)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as out:
            out.write(text)
    else:
        sys.stdout.write(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
