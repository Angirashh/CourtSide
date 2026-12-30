"""docs/deployment_aws.md WI-5: the flag file end_tournament touches to ask the `backup`
compose service to dump sooner. Only the API side -- backup.sh noticing the file and actually
dumping needs a container, verified manually against MinIO, not here.
"""
from app.core.config import settings
from app.services.backup_trigger import trigger_backup_now


def test_noop_when_trigger_path_unset(monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_TRIGGER_PATH", "")
    trigger_backup_now()  # must not raise


def test_touches_the_flag_file(tmp_path, monkeypatch):
    flag_path = tmp_path / "backup-now"
    monkeypatch.setattr(settings, "BACKUP_TRIGGER_PATH", str(flag_path))

    trigger_backup_now()

    assert flag_path.exists()


def test_missing_parent_directory_logs_instead_of_raising(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_TRIGGER_PATH", str(tmp_path / "no-such-dir" / "backup-now"))

    trigger_backup_now()  # must not raise, even though the parent directory doesn't exist
