import unittest
from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from scripts import update_kiosk


class UpdateIntervalTests(unittest.TestCase):
    def test_reads_update_interval_and_defaults_to_disabled(self):
        with TemporaryDirectory() as directory:
            config_path = Path(directory) / "calendar.ini"
            config_path.write_text("[settings]\nupdate-interval-minutes = 12\n")
            with patch.object(update_kiosk, "PROJECT_DIR", Path(directory)):
                self.assertEqual(update_kiosk.read_update_interval(), 12)

            config_path.write_text("[calendar]\ntype = icloud\n")
            with patch.object(update_kiosk, "PROJECT_DIR", Path(directory)):
                self.assertEqual(update_kiosk.read_update_interval(), 0)

    def test_rejects_invalid_update_interval(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "calendar.ini").write_text(
                "[settings]\nupdate-interval-minutes = -1\n"
            )
            with patch.object(update_kiosk, "PROJECT_DIR", Path(directory)):
                with self.assertRaisesRegex(ValueError, "non-negative integer"):
                    update_kiosk.read_update_interval()


class UpdateCycleTests(unittest.TestCase):
    def test_resets_local_work_runs_setup_and_restarts_for_a_new_commit(self):
        output = [
            None,
            CompletedProcess([], 0, stdout="old\n"),
            CompletedProcess([], 0, stdout="new\n"),
            None,
            None,
            None,
            CompletedProcess([], 0, stdout="new\n"),
        ]
        with patch.object(
            update_kiosk, "git_as_account", side_effect=output
        ) as git, patch.object(update_kiosk, "SETUP_SCRIPT", Path("setup.sh")), patch(
            "scripts.update_kiosk.subprocess.run"
        ) as run:
            self.assertTrue(update_kiosk.update_once("kiosk"))

        self.assertEqual(
            git.call_args_list,
            [
                call("kiosk", "fetch", "origin", "main"),
                call("kiosk", "rev-parse", "HEAD", capture_output=True),
                call("kiosk", "rev-parse", "origin/main", capture_output=True),
                call("kiosk", "check-ignore", "-q", "--", "calendar.ini"),
                call(
                    "kiosk",
                    "clean",
                    "-fd",
                    "-e",
                    "/calendar.ini",
                    "-e",
                    "/.homekiosk-update-pending",
                ),
                call("kiosk", "reset", "--hard", "origin/main"),
                call("kiosk", "rev-parse", "HEAD", capture_output=True),
            ],
        )
        self.assertEqual(
            [entry.args[0] for entry in run.call_args_list],
            [
                ["bash", "setup.sh", "kiosk"],
                ["systemctl", "restart", "getty@tty1.service"],
            ],
        )
        self.assertEqual(
            run.call_args_list[0].kwargs["env"]["HOMEKIOSK_UPDATE_IN_PROGRESS"],
            "1",
        )

    def test_skips_setup_when_already_up_to_date(self):
        output = [
            None,
            CompletedProcess([], 0, stdout="same\n"),
            CompletedProcess([], 0, stdout="same\n"),
        ]
        with TemporaryDirectory() as directory, patch.object(
            update_kiosk, "PENDING_SETUP_MARKER", Path(directory) / "pending"
        ), patch.object(
            update_kiosk, "git_as_account", side_effect=output
        ), patch("scripts.update_kiosk.subprocess.run") as run:
            self.assertFalse(update_kiosk.update_once("kiosk"))
        run.assert_not_called()

    def test_retries_setup_when_marker_is_pending_at_current_commit(self):
        output = [
            None,
            CompletedProcess([], 0, stdout="same\n"),
            CompletedProcess([], 0, stdout="same\n"),
        ]
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "pending"
            marker.write_text("pending\n")
            with patch.object(
                update_kiosk, "PENDING_SETUP_MARKER", marker
            ), patch.object(
                update_kiosk, "git_as_account", side_effect=output
            ), patch.object(
                update_kiosk, "SETUP_SCRIPT", Path("setup.sh")
            ), patch("scripts.update_kiosk.subprocess.run") as run:
                self.assertTrue(update_kiosk.update_once("kiosk"))

            self.assertFalse(marker.exists())
            self.assertEqual(
                [entry.args[0] for entry in run.call_args_list],
                [
                    ["bash", "setup.sh", "kiosk"],
                    ["systemctl", "restart", "getty@tty1.service"],
                ],
            )

    def test_preserves_calendar_ini_if_it_is_not_ignored(self):
        output = [
            None,
            CompletedProcess([], 0, stdout="old\n"),
            CompletedProcess([], 0, stdout="new\n"),
            CalledProcessError(1, ["git", "check-ignore"]),
        ]
        with patch.object(
            update_kiosk, "git_as_account", side_effect=output
        ) as git, patch("scripts.update_kiosk.subprocess.run") as run:
            with self.assertRaises(CalledProcessError):
                update_kiosk.update_once("kiosk")
        self.assertEqual(len(git.call_args_list), 4)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
