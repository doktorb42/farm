import unittest
from peva.windows.discovery import GameWindow, WindowNotVerified, choose_target, is_game_exe


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.peva = GameWindow(111, 10, '[#] LastZ [#]', r'D:\AppData\Last Z\Game\Survival.exe')
        self.main = GameWindow(222, 20, '[#] LastZ [#]', r'D:\AppData\Last Z\Game\Survival.exe')

    def test_two_identical_titles_target_only_peva(self):
        box = lambda pid: {10:'PEva', 20:'main'}.get(pid)
        self.assertEqual(choose_target([self.main, self.peva], 'PEva', box), self.peva)

    def test_case_insensitive_box(self):
        self.assertEqual(choose_target([self.peva], 'peva', lambda _:'PEVA'), self.peva)

    def test_ambiguity_never_guessed(self):
        with self.assertRaises(WindowNotVerified):
            choose_target([self.main, self.peva], 'PEva', lambda _:'PEva')

    def test_absent_box_does_not_fall_back_to_main(self):
        with self.assertRaises(WindowNotVerified):
            choose_target([self.main], 'PEva', lambda _:'main')

    def test_wrong_exe_rejected(self):
        fake = GameWindow(111, 10, 'LastZ', r'D:\Program\Launcher.exe')
        with self.assertRaises(WindowNotVerified):
            choose_target([fake], 'PEva', lambda _:'PEva')

    def test_executable_match(self):
        self.assertTrue(is_game_exe(r'C:\Game\SURVIVAL.EXE'))
        self.assertFalse(is_game_exe(r'C:\Game\Survival.exe.bad'))

    def test_unknown_box_fails_closed(self):
        with self.assertRaises(WindowNotVerified):
            choose_target([self.peva], 'PEva', lambda _:None)

if __name__ == '__main__':
    unittest.main()


class BindingRevalidationTests(unittest.TestCase):
    class FakeWindows:
        window_pid = staticmethod(lambda hwnd: 42)
        path_for_pid = staticmethod(lambda pid: r'D:\AppData\Last Z\Game\Survival.exe')

    def setUp(self):
        self.binding = GameWindow(99, 42, 'LastZ', r'D:\AppData\Last Z\Game\Survival.exe')
        self.fake = self.FakeWindows()

    def test_liveness_confirmed(self):
        from peva.windows.discovery import WindowsWindowReader
        self.assertTrue(WindowsWindowReader.verify_live(self.fake, self.binding, 'PEva', lambda _:'PEva'))

    def test_wrong_sandbox_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        self.assertFalse(WindowsWindowReader.verify_live(self.fake, self.binding, 'PEva', lambda _:'main'))

    def test_reused_hwnd_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        self.fake.window_pid = lambda _: 99
        self.assertFalse(WindowsWindowReader.verify_live(self.fake, self.binding, 'PEva', lambda _:'PEva'))

    def test_different_exe_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        self.fake.path_for_pid = lambda _: r'D:\Games\Other\Survival.exe'
        self.assertFalse(WindowsWindowReader.verify_live(self.fake, self.binding, 'PEva', lambda _:'PEva'))

    def test_unknown_sandbox_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        self.assertFalse(WindowsWindowReader.verify_live(self.fake, self.binding, 'PEva', lambda _:None))


class TypedFailureTests(unittest.TestCase):
    def test_not_found_and_ambiguous_are_distinct(self):
        from peva.windows.discovery import WindowAmbiguous, WindowNotFound
        a = GameWindow(1, 10, 'x', r'C:\G\Survival.exe')
        b = GameWindow(2, 11, 'x', r'C:\G\Survival.exe')
        with self.assertRaises(WindowNotFound):
            choose_target([a], 'PEva', lambda _: 'main')
        with self.assertRaises(WindowAmbiguous):
            choose_target([a, b], 'PEva', lambda _: 'PEva')

    def test_main_account_never_chosen_even_if_first_and_foreground(self):
        main = GameWindow(1, 10, '[#] LastZ [#]', r'D:\AppData\Main\Survival.exe')
        peva = GameWindow(2, 11, '[#] LastZ [#]', r'D:\AppData\PEva\Game\Survival.exe')
        box = {10: 'LastZ_Main', 11: 'PEva'}.get
        self.assertEqual(choose_target([main, peva], 'PEva', box).pid, 11)

    def test_sandbox_lookup_error_fails_closed(self):
        def boom(_):
            raise OSError("SbieApi failed")
        with self.assertRaises(OSError):
            choose_target([GameWindow(1, 10, 'x', r'C:\G\Survival.exe')], 'PEva', boom)


class ProcessRestartTests(unittest.TestCase):
    class Fake:
        window_pid = staticmethod(lambda hwnd: 42)
        path_for_pid = staticmethod(lambda pid: r'D:\G\Survival.exe')
        process_started = staticmethod(lambda pid: 1000)

    def test_same_pid_different_start_time_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        binding = GameWindow(99, 42, 'LastZ', r'D:\G\Survival.exe', process_started=999)
        self.assertFalse(WindowsWindowReader.verify_live(self.Fake(), binding, 'PEva', lambda _: 'PEva'))

    def test_same_start_time_accepted(self):
        from peva.windows.discovery import WindowsWindowReader
        binding = GameWindow(99, 42, 'LastZ', r'D:\G\Survival.exe', process_started=1000)
        self.assertTrue(WindowsWindowReader.verify_live(self.Fake(), binding, 'PEva', lambda _: 'PEva'))

    def test_box_lookup_exception_rejected(self):
        from peva.windows.discovery import WindowsWindowReader
        binding = GameWindow(99, 42, 'LastZ', r'D:\G\Survival.exe', process_started=1000)
        def boom(_):
            raise OSError("x")
        self.assertFalse(WindowsWindowReader.verify_live(self.Fake(), binding, 'PEva', boom))
