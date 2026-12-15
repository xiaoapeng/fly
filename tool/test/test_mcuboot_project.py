"""Exercise menu, template ownership, opt-in tooling and generated key lifecycle."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tool/python"))
from project_new import write_menu
from template_packs import discover, load_project

BOOT = "support/mcuboot"
BOARD = "frdm-mcxn947-core0"
LOCAL = SDK / ".venv" / ("Scripts/imgtool.exe" if os.name == "nt" else "bin/imgtool")
IMGTOOL = os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool") or (str(LOCAL) if LOCAL.is_file() else None)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="fly mcuboot ")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.env = dict(os.environ, FLY_AUTO_SETUP_PY="0", FLY_MCUBOOT_IMGTOOL=str(self.root / "missing"))
        self.env.pop("FLY_MCUBOOT_SIGNING_KEY", None)

    def create(self, name, *args, template="freertos-nanosig", board=BOARD, success=True):
        command = [sys.executable, "-B", str(SDK / "tool/python/project_new.py"), "new", name,
                   "--board", board, "--template", template, "--output", str(self.root / name), *args]
        result = subprocess.run(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=30)
        text = result.stdout.decode("utf-8", errors="replace")
        self.assertNotIn("-----BEGIN", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(result.returncode, 0 if success else 1, text)
        return text

    def test_menu_uses_the_same_board_and_template_filter(self):
        import kconfiglib
        menu = self.root / "Kconfig"
        registry = discover(SDK / "templates")
        names, _ = write_menu(menu, registry, SDK / "templates/scaffold")
        with patch.dict(os.environ, FLY_NEW_INITIAL_PATH=str(self.root / "example")):
            config = kconfiglib.Kconfig(str(menu))
        boot = config.syms[names[BOOT]]
        config.syms[names["board/" + BOARD]].set_value(2)
        config.syms[names["app/baremetal"]].set_value(2)
        self.assertEqual(boot.visibility, 0)
        for template in ("baremetal-nanosig", "freertos-nanosig"):
            config.syms[names["app/" + template]].set_value(2)
            self.assertEqual(boot.visibility, 2)
            self.assertEqual(boot.tri_value, 0)
            boot.set_value(2)
            self.assertEqual(config.syms[names["tool/jlink"]].tri_value, 2)
            self.assertEqual(config.syms[names["tool/renode"]].visibility, 0)
            boot.set_value(0)

    def test_plain_project_and_unsupported_combinations_need_no_imgtool(self):
        self.create("plain", "--pack", "tool/jlink")
        self.assertFalse((self.root / "plain/mcuboot").exists())
        self.assertFalse((self.root / "plain/.fly-dev-keys").exists())
        self.assertNotIn("MCUboot", (self.root / "plain/README.md").read_text(encoding="utf-8"))
        for args in ({"template": "baremetal"}, {"board": "nucleo-f767zi"}):
            self.assertIn("MCUboot requires", self.create("bad", "--mcuboot", success=False, **args))
        self.assertIn("J-Link", self.create("bad", "--mcuboot", "--no-tools", success=False))
        self.assertIn("pip install imgtool==2.5.0", self.create("bad", "--mcuboot", success=False))
        self.assertFalse((self.root / "bad").exists())

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_authenticated_layout_and_exact_signed_capacity(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.create("mcx", "--mcuboot")
        project = self.root / "mcx"
        private = project / ".fly-dev-keys/private.pem"
        public = project / "mcuboot/public.pem"
        verify = runpy.run_path(str(SDK / "package/mcuboot/mcuboot_image.py"))["verify_image"]
        layout = "fly:frdm-mcxn947-core0:offset-v1"
        info = dict(header_size=0x400, slot_size=0x30000, align=16, version="1.0.0+0",
                    public_key=public.read_text(), boot_size=8, boot_sha256="0" * 64,
                    trailer_size=0x2000, layout=layout)
        raw = self.root / "payload.bin"
        signed = self.root / "app.signed.bin"

        def sign(profile):
            subprocess.run([IMGTOOL, "sign", "-k", private, "--version", "1.0.0+0", "--pad-header",
                            "--header-size", "1024", "--align", "16", "--slot-size", "196608",
                            "--custom-tlv", "0xa0", profile, raw, signed], check=True, capture_output=True)
            return signed.read_bytes()

        with patch.dict(os.environ, FLY_MCUBOOT_IMGTOOL=IMGTOOL):
            raw.write_bytes(bytes(256))
            other = sign("fly:other-board:offset-v1")
            subprocess.run([IMGTOOL, "verify", "-k", public, signed], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, "protected layout TLV"):
                verify(other, info)
            # DER ECDSA signatures vary by a few bytes. Adjust the raw payload
            # until both complete signed files hit their exact test boundary.
            for wanted in (0x2e000, 0x2e001):
                size = wanted - 1024 - (8 + len(layout)) - 80 - 71
                for _ in range(64):
                    raw.write_bytes(bytes(size))
                    data = sign(layout)
                    if len(data) == wanted:
                        break
                    size += wanted - len(data)
                self.assertEqual(len(data), wanted)
                subprocess.run([IMGTOOL, "verify", "-k", public, signed], check=True, capture_output=True)
                if wanted == 0x2e000:
                    self.assertEqual(verify(data, info), raw.read_bytes())
                else:
                    with self.assertRaisesRegex(ValueError, "exceeds slot capacity"):
                        verify(data, info)

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_keys_and_examples_are_created_once_and_existing_trust_is_reusable(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.assertIn("Back up", self.create("first", "--mcuboot"))
        first = self.root / "first"
        self.assertEqual({p.id for p in load_project(first).packs if p.kind == "tool"}, {"tool/jlink"})
        self.assertIn(BOOT, json.loads((first / "fly.project.json").read_text())["packs"])
        for path in ("mcuboot.py", "mcuboot/project.cmake", "app/biz/update.c", "mcuboot/public.pem"):
            self.assertTrue((first / path).is_file(), path)
        for guide in (first / "README.md", first / "mcuboot/README.md"):
            text = guide.read_text(encoding="utf-8")
            for command in ("python3 mcuboot.py upgrade", "./build.sh make_img --via jlink --artifact",
                            "./log.sh --partition BOOT", "./log.sh --partition APP"):
                self.assertIn(command, text)
            self.assertNotIn("./build.sh export", text)
        private = first / ".fly-dev-keys/private.pem"
        digest = sha256(private.read_bytes()).digest()
        self.create("first", "--mcuboot", success=False)
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(private)
        self.create("other", "--mcuboot", template="baremetal-nanosig")
        self.assertEqual((first / "mcuboot/public.pem").read_text(), (self.root / "other/mcuboot/public.pem").read_text())
        self.assertFalse((self.root / "other/.fly-dev-keys").exists())
        self.assertEqual(sha256(private.read_bytes()).digest(), digest)
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(self.root / "missing.pem")
        self.assertIn("Restore", self.create("missing", "--mcuboot", success=False))
        self.assertFalse((self.root / "missing").exists())


if __name__ == "__main__":
    unittest.main()
