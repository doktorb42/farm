"""Leftover llama-server detection: only OUR exe on OUR port."""
import unittest

from peva.winjob import matches

EXE = r"D:\x\llama-server.exe"


class StaleTests(unittest.TestCase):
    def test_same_exe_and_port(self):
        self.assertTrue(matches(f'"{EXE}" -m a.gguf --port 8092 --host 127.0.0.1', EXE, 8092, EXE))

    def test_other_port_or_exe_is_left_alone(self):
        self.assertFalse(matches(f'"{EXE}" -m a.gguf --port 8093', EXE, 8092, EXE))
        self.assertFalse(matches('llama-server.exe --port 8092', r"C:\other\llama-server.exe", 8092, EXE))
        self.assertFalse(matches(f'"{EXE}" -m a.gguf', EXE, 8092, EXE))


if __name__ == "__main__":
    unittest.main()
