"""dev89: an Intel Python under Rosetta on Apple Silicon is still an Apple Silicon Mac; no real sysctl is asked."""
import unittest
from unittest import mock

from redlite import hardware


class TranslatedPythonTests(unittest.TestCase):
    def test_what_each_machine_is(self):
        for system, machine, arm64, apple, translated in (("Darwin", "x86_64", "1", True, True),     # Rosetta
                                                          ("Darwin", "x86_64", None, False, False),  # an Intel Mac
                                                          ("Darwin", "arm64", "1", True, False),
                                                          ("Linux", "x86_64", "1", False, False)):
            with self.subTest(system=system, machine=machine, arm64=arm64), \
                    mock.patch.object(hardware.platform, "system", return_value=system), \
                    mock.patch.object(hardware.platform, "machine", return_value=machine), \
                    mock.patch.object(hardware, "_sysctl", side_effect={"hw.optional.arm64": arm64}.get):
                hw = hardware.detect(".")
                self.assertEqual((hw.is_apple_silicon, hw.translated), (apple, translated))


if __name__ == "__main__":
    unittest.main()
