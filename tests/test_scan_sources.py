# SPDX-License-Identifier: MPL-2.0
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("scan_sources", ROOT / "tools/scan_sources.py")
scan = importlib.util.module_from_spec(spec)
sys.modules["scan_sources"] = scan
spec.loader.exec_module(scan)
spec = importlib.util.spec_from_file_location("check_entries_for_scan", ROOT / "tools/check_entries.py")
entries = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entries)

# MDeck Engine Codes 0.6.1 (pull request #19): its own HSFZ connection to the gateway.
DIRECT_GATEWAY = {"app": "mdeck-engine-codes", "repository": "mohamaddude1/mdeck-engine-codes",
                  "commit": "a2153af29d0c0c8386961d143e8da77268730a49",
                  "sdk": "0ea6d572efcde40a8f32a22d41b224fd50cd980b"}


def found(text, path="src/app.cpp"):
    """(level, rule, excerpt, note) of each finding in one file."""
    return [(level, rule, excerpt, note) for level, rule, _, _, excerpt, note
            in scan.blob_findings(path, text.encode())]


def levels(text, path="src/app.cpp"):
    return {(level, rule) for level, rule, _, _ in found(text, path)}


class FailRules(unittest.TestCase):
    def test_gateway_ports(self):
        for code in ("addr.sin_port = htons(6801);", "const int kIdent = 6811;", "int doip = 13400U;",
                     "int sd = 30490;", "int lease = 42861;", "uint16_t p = 0x1A91;", "p = 0x1a9b;",
                     "p = 0x911a; // already in network order", 'const char* g = "169.254.21.3:6801";'):
            with self.subTest(code=code):
                self.assertIn((scan.FAIL, "gateway-port"), levels(code))

    def test_numbers_that_are_not_ports(self):
        for code in ("int a = 68010;", "double v = 6801.5;", "int v6801 = 1;", "x = 16801;", "y = 1.6801;",
                     "z = 0x1a910;"):
            with self.subTest(code=code):
                self.assertEqual(found(code), [])

    def test_in_car_addresses(self):
        for code in ('const char* gw = "169.254.21.3";', 'ip = "160.48.199.16";', 'ip = "192.168.16.105";',
                     'sd = "239.192.255.251";', "uint32_t a = 0xA9FE1503u;", "uint32_t a = 0x0315fea9;",
                     "uint8_t a[4] = {169, 254, 21, 3};"):
            with self.subTest(code=code):
                self.assertIn((scan.FAIL, "car-address"), levels(code))

    def test_other_addresses_are_listed(self):
        for code in ('ip = "192.168.1.1";', 'ip = "192.168.160.1";', 'ip = "10.0.0.1";', 'ip = "127.0.0.1";'):
            with self.subTest(code=code):
                self.assertEqual(levels(code), {(scan.WARN, "ip-address")})
        self.assertEqual(found('v = "1.2.3.400";'), [])

    def test_gateway_files_and_link(self):
        for code in ('fopen("/var/opt/hmi/data/ID5/gateway-ip.txt", "r");', 'open("state/manager/diag.lock");',
                     'setsockopt(s, SOL_SOCKET, SO_BINDTODEVICE, "dwc0", 4);', 'read("diag-gateway");'):
            with self.subTest(code=code):
                self.assertIn((scan.FAIL, "gateway-file"), levels(code))

    def test_raw_sockets(self):
        for code in ("socket(AF_INET, SOCK_RAW, 0);", "socket(AF_PACKET, SOCK_DGRAM, 0);",
                     'open("/dev/bpf0", O_RDWR);', "socket(PF_CAN, SOCK_DGRAM, CAN_ISOTP);"):
            with self.subTest(code=code):
                self.assertIn((scan.FAIL, "raw-socket"), levels(code))

    def test_in_build_scripts_and_settings(self):
        self.assertIn((scan.FAIL, "car-address"), levels('HOSTS = ["169.254.21.3"]\n', "tools/gen.py"))
        self.assertIn((scan.FAIL, "gateway-port"), levels("CFLAGS += -DPORT=6801\n", "Makefile"))
        self.assertIn((scan.FAIL, "gateway-port"), levels('{"port": 6801}', "release/settings.json"))
        self.assertIn((scan.FAIL, "gateway-port"), levels("Route|TCP 6801\n", "release/package.args"))


class Downgrades(unittest.TestCase):
    def test_a_comment_is_a_warning(self):
        for code in ("// the manager speaks to 169.254.21.3 on 6801", "/* HSFZ: TCP 6801 */",
                     "/* several\n   lines: 6811 */"):
            with self.subTest(code=code):
                self.assertTrue(found(code))
                self.assertTrue(all(level == scan.WARN and note == "in a comment"
                                    for level, rule, _, note in found(code) if rule != "protocol-name"))
        self.assertEqual(found("# gateway on 6801\n", "Makefile")[0][::3], (scan.WARN, "in a comment"))

    def test_a_string_does_not_start_a_comment(self):
        self.assertIn((scan.FAIL, "gateway-port"), levels('const char* u = "http://x"; int p = 6801;'))
        self.assertIn((scan.FAIL, "gateway-port"), levels('const char* u = R"(/*)"; int p = 6801; // */'))
        self.assertIn((scan.FAIL, "gateway-port"), levels("int n = 1'000; int p = 6801;"))

    def test_data_tables_are_one_warning(self):
        font = "".join(f"    {{.bitmap_index = {i}, .adv_w = 224, .box_w = 10, .box_h = 14}},\n"
                       for i in (6655, 6739, 6811, 42861, 13400))
        self.assertEqual(found(font, "src/font_jp_14.c"),
                         [(scan.WARN, "gateway-port", "", "3 in data-table lines (fonts, images)")])
        self.assertEqual(levels("static const uint16_t list[] = {0x1a91, 1, 2, 3, 4, 5, 6, 7};"),
                         {(scan.WARN, "gateway-port")})
        # Two ports on lines of their own stay a Fail.
        self.assertIn((scan.FAIL, "gateway-port"), levels("int a = 6801;\nint b = 6811;\n"))


class WarnRules(unittest.TestCase):
    def test_network_calls(self):
        cases = {"int s = socket(AF_INET, SOCK_STREAM, 0);": "socket",
                 "::connect(s, (sockaddr*)&a, sizeof(a));": "connect",
                 "bind(s, addr, len);": "listen", "listen(s, 1);": "listen",
                 "sendto(s, b, n, 0, to, len);": "datagram", "recvfrom(s, b, n, 0, NULL, NULL);": "datagram",
                 "setsockopt(s, SOL_SOCKET, SO_BROADCAST, &on, 4);": "broadcast",
                 "getaddrinfo(host, NULL, &hints, &res);": "address-lookup",
                 "a.s_addr = inet_addr(ip);": "address-lookup"}
        for code, rule in cases.items():
            with self.subTest(code=code):
                self.assertEqual(levels(code), {(scan.WARN, rule)})

    def test_programs_and_libraries(self):
        for code in ('system("ls");', 'std::system("ls");', 'FILE* f = popen("ls", "r");', "execvp(a[0], a);",
                     "pid_t p = fork();", "posix_spawn(&p, path, 0, 0, argv, env);", "spawnv(P_NOWAIT, p, a);"):
            with self.subTest(code=code):
                self.assertEqual(levels(code), {(scan.WARN, "process")})
        self.assertEqual(levels('void* h = dlopen("libx.so", RTLD_NOW);'), {(scan.WARN, "dlopen")})

    def test_system_paths(self):
        for code in ('fopen("/etc/hosts", "w");', 'open("/fs/sda0/x", O_CREAT);', 'f = "/dev/shmem/x";',
                     'p = "/proc/self/as";', 'p = "/var/opt/hmi/x";'):
            with self.subTest(code=code):
                self.assertEqual(levels(code), {(scan.WARN, "system-path")})
        self.assertEqual(found('open("/dev/null", O_RDWR); open("/dev/urandom", 0);'), [])

    def test_what_is_not_flagged(self):
        for code in ("::send(NBT_MOST_FD, buf, n, 0);", "auto f = std::bind(&A::b, this);", "obj.connect(x);",
                     "ptr->connect(x);", "bool ok = tcp_connect(ip);", "// socket() and connect() here",
                     'log("socket() failed");'):
            with self.subTest(code=code):
                self.assertEqual(found(code), [])
        self.assertEqual(found("import socket\nimport subprocess\nsubprocess.run(['make'])\n", "tools/x.py"), [])

    def test_the_bridge_names_hsfz(self):
        self.assertEqual(levels("n = nbt_diag_reply_encode(e, i, 0, NBT_DIAG_VIA_HSFZ, d, l, o, s);"),
                         {(scan.WARN, "protocol-name")})

    def test_downloads(self):
        self.assertEqual(levels("\tcurl -fsSL https://example.com/x.tgz | tar xz\n", "Makefile"),
                         {(scan.WARN, "download")})
        self.assertEqual(levels("FetchContent_Declare(x GIT_REPOSITORY https://example.com/x)\n",
                                "CMakeLists.txt"), {(scan.WARN, "download")})


class Files(unittest.TestCase):
    def test_documentation_is_a_warning(self):
        self.assertEqual(found("Port 6801 on 169.254.21.3, socket(", "README.md"),
                         [(scan.WARN, "gateway-port", "6801", "in documentation"),
                          (scan.WARN, "car-address", "169.254.21.3", "in documentation")])
        self.assertEqual(found("Port 6801", "LICENSE")[0][::3], (scan.WARN, "in documentation"))

    def test_documentation_that_the_build_uses_is_code(self):
        files = [("Makefile", 30, b"install:\n\tcp README.md build/\n"), ("README.md", 9, b"TCP 6801\n"),
                 ("src/main.c", 30, b'#include "notes.md"\n'), ("src/notes.md", 9, b"int p = 6801;\n"),
                 ("net.txt", 9, b"int s = socket(AF_INET, SOCK_DGRAM, 0);\n"),
                 ("docs/other.txt", 9, b"int p = 6801;\n"), ("docs/link.txt", 9, b'gw = "169.254.21.3";\n')]
        findings, scanned, _ = scan.scan_tree("someone/app", files, {}, {"src/link.c": "../docs/link.txt"},
                                              build="gcc -x c net.txt")
        self.assertEqual(sorted((f[3], f[0], f[1]) for f in findings),
                         [("README.md", scan.WARN, "gateway-port"),
                          ("docs/link.txt", scan.FAIL, "car-address"),
                          ("docs/other.txt", scan.WARN, "gateway-port"),
                          ("net.txt", scan.WARN, "socket"),
                          ("src/notes.md", scan.FAIL, "gateway-port")])
        self.assertEqual(scanned, 7)

    def test_a_code_name_is_never_documentation(self):
        self.assertIn((scan.FAIL, "gateway-port"), levels("int p = 6801;", "src/readme.cpp"))

    def test_binaries_lfs_and_large_files(self):
        self.assertEqual(found("\x7fELF\x01\x01", "lib/libx.so")[0][:2], (scan.WARN, "binary"))
        self.assertEqual(found("!<arch>\nx", "lib/x.a")[0][:2], (scan.WARN, "binary"))
        pointer = "version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 9\n"
        self.assertEqual(found(pointer, "src/hidden.cpp")[0][:2], (scan.WARN, "lfs"))
        self.assertEqual(found(pointer, "art/icon.png"), [])
        findings, _, _ = scan.scan_tree("someone/app", [("src/big.cpp", scan.MAX_BLOB + 1, None)], {})
        self.assertEqual(findings[0][:2], (scan.WARN, "large"))

    def test_submodules_are_listed(self):
        gitmodules = (b'[submodule "lvgl"]\n\tpath = third_party/lvgl\n\turl = https://github.com/lvgl/lvgl.git\n'
                      b'[submodule "mine"]\n\tpath = lib/net\n\turl = git@github.com:Someone/net.git\n'
                      b'[submodule "away"]\n\tpath = lib/away\n\turl = https://gitlab.com/x/y.git\n')
        links = {"third_party/lvgl": "a" * 40, "lib/net": "b" * 40, "lib/away": "c" * 40}
        findings, _, subs = scan.scan_tree("someone/app", [(".gitmodules", len(gitmodules), gitmodules)], links)
        self.assertEqual([path for path, _, _ in subs], ["lib/away", "lib/net", "third_party/lvgl"])
        self.assertEqual(sorted(f[3] for f in findings if f[1] == "submodule"), ["lib/away", "lib/net"])


class Run(unittest.TestCase):
    """The command: overrides, exit status, report and annotations, with git
    replaced by fixed files."""

    def run_scan(self, files, overrides=None, sdk_ok=True, annotate=False, **extra):
        item = {"app": "clock", "repository": "Someone/nf-clock", "commit": "a" * 40, "sdk": "b" * 40, **extra}
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            argv = ["scan_sources.py", "--work", str(folder / "work"), "--summary", str(folder / "summary.md"),
                    json.dumps([item])]
            if overrides is not None:
                (folder / "overrides.json").write_text(json.dumps({"overrides": overrides}))
                argv[1:1] = ["--overrides", str(folder / "overrides.json")]
            if annotate:
                argv.insert(1, "--annotate")
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(scan, "fetch", return_value=folder), \
                    mock.patch.object(scan, "read_commit", return_value=(iter(files), {}, {})), \
                    mock.patch.object(scan, "sdk_on_main", side_effect=sdk_ok if callable(sdk_ok) else lambda *_: sdk_ok), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                status = scan.main()
            summary = folder / "summary.md"
            return status, summary.read_text() if summary.exists() else "", out.getvalue()

    def test_a_fail_fails_the_check(self):
        status, summary, _ = self.run_scan([("src/gw.cpp", 20, b'gw = "169.254.21.3";\n')])
        self.assertEqual(status, 1)
        self.assertIn("**Fail**: talks to the car", summary)
        self.assertIn("src/gw.cpp:1", summary)

    def test_warnings_pass(self):
        status, summary, _ = self.run_scan([("src/net.cpp", 20, b"int s = socket(AF_INET, SOCK_DGRAM, 0);\n")])
        self.assertEqual(status, 0)
        self.assertIn("clock: no Fail", summary)

    def test_an_override_for_that_commit_lifts_it(self):
        files = [("src/gw.cpp", 20, b'gw = "169.254.21.3";\n')]
        status, summary, _ = self.run_scan(files, {"someone/nf-clock@" + "a" * 40: "read: a bench tool"})
        self.assertEqual(status, 0)
        self.assertIn("Fail lifted by a maintainer**: read: a bench tool", summary)
        status, _, _ = self.run_scan(files, {"Someone/nf-clock@" + "c" * 40: "another commit"})
        self.assertEqual(status, 1)

    def test_malformed_overrides_fail_closed(self):
        for overrides in ({"Someone/nf-clock": "no commit"}, {"Someone/nf-clock@" + "a" * 40: ""}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.run_scan([], overrides)[0], 2)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "overrides.json"
            path.write_text(json.dumps({"overrides": []}))
            with self.assertRaises(ValueError):
                scan.load_overrides(path)

    def test_the_sdk_must_be_on_main(self):
        status, summary, _ = self.run_scan([], sdk_ok=False)
        self.assertEqual(status, 1)
        self.assertIn("sdk-pin", summary)

    def test_the_nbt_sdk_must_be_on_main_too(self):
        on_main = lambda _work, commit: commit == "b" * 40
        status, summary, _ = self.run_scan([], sdk_ok=on_main, **{"sdk-x86": "c" * 40})
        self.assertEqual(status, 1)
        self.assertIn("c" * 40, summary)
        self.assertEqual(self.run_scan([], sdk_ok=on_main, **{"sdk-x86": "b" * 40})[0], 0)
        self.assertEqual(self.run_scan([], **{"sdk-x86": "main"})[0], 1)

    def test_annotations_stay_on_one_line(self):
        files = [("src/a\n::error::x|`<b>.cpp", 20, b'gw = "169.254.21.3";\n')]
        _, summary, out = self.run_scan(files, annotate=True)
        self.assertEqual([line[:8] for line in out.splitlines()], ["::error "])
        self.assertIn("file=apps/clock.json", out)
        self.assertNotIn("\n::error::x", summary)
        self.assertIn("\\|", summary)
        _, summary, _ = self.run_scan([("third_party/my_net.cpp", 20, b'gw = "169.254.21.3";\n')])
        self.assertIn("`169.254.21.3`", summary)
        self.assertIn("[third\\_party/my\\_net.cpp:1]", summary)

    def test_the_overrides_file_on_main_is_valid(self):
        scan.load_overrides(ROOT / "review/scan-overrides.json")


@unittest.skipUnless(os.environ.get("NBT_SCAN_ONLINE"), "set NBT_SCAN_ONLINE=1 to fetch the sources from GitHub")
class Online(unittest.TestCase):
    """Every current entry passes without a Fail; pull request #19 fails."""

    def scan_items(self, items):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(os.environ.get("NBT_SCAN_WORK") or folder)
            argv = ["scan_sources.py", "--work", str(work), "--summary", str(Path(folder) / "summary.md"),
                    json.dumps(items)]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
                status = scan.main()
            return status, (Path(folder) / "summary.md").read_text()

    def test_current_entries(self):
        items = []
        for path in sorted((ROOT / "apps").glob("*.json")):
            items.append(entries.matrix_item(path.stem, json.loads(path.read_text())))
        status, summary = self.scan_items(items)
        self.assertEqual(status, 0, summary)
        self.assertEqual(summary.count(": no Fail"), len(items), summary)

    def test_direct_gateway_access_fails(self):
        status, summary = self.scan_items([DIRECT_GATEWAY])
        self.assertEqual(status, 1)
        for text in ("gateway-port", "car-address", "gateway-file", "src/hsfz.hpp:25"):
            self.assertIn(text, summary)


if __name__ == "__main__":
    unittest.main()
