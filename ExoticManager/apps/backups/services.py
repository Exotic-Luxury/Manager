"""Queue and execute privileged PostgreSQL recovery jobs."""

from pathlib import Path
from typing import cast

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import record_change
from apps.backups.database import RecoveryError, make_archive, recover_archive
from apps.backups.models import BackupJob, JobStatus, RecoveryJob, RestoreJob
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.users.models import User

WORKER_LOCK = 1588890642


def archive_path(job: BackupJob) -> Path:
    return Path(settings.BACKUP_ROOT) / f"{job.pk}.dump"


def audit_job(job: RecoveryJob, action: str, version: int) -> None:
    record_change(
        business=job.business,
        actor=job.requested_by,
        resource="backups",
        object_id=job.pk,
        version=version,
        action=action,
        before=None,
        after={
            "id": str(job.pk),
            "status": job.status,
            "job_type": "backup" if isinstance(job, BackupJob) else "restore",
        },
    )


@transaction.atomic
def request_backup(business: Business, actor: User) -> BackupJob:
    business = lock_business(actor, business, "backups")
    job = BackupJob.objects.create(business=business, requested_by=actor)
    audit_job(job, "queued", 1)
    return job


@transaction.atomic
def request_restore(backup: BackupJob, actor: User) -> RestoreJob:
    business = lock_business(actor, backup.business, "backups")
    backup = BackupJob.objects.select_for_update().get(pk=backup.pk, business=business)
    if backup.status != JobStatus.SUCCEEDED:
        raise ValidationError("La copia debe estar completada para restaurarla.")
    job = RestoreJob.objects.create(backup=backup, business=business, requested_by=actor)
    audit_job(job, "queued", 1)
    return job


@transaction.atomic
def claim[Job: (BackupJob, RestoreJob)](model: type[Job]) -> Job | None:
    job = (
        model.objects.select_for_update()
        .filter(status__in=[JobStatus.PENDING, JobStatus.RUNNING])
        .order_by("created_at", "id")
        .first()
    )
    if job is None:
        return None
    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.started_at = timezone.now()
    job.save(update_fields=["status", "attempts", "started_at", "updated_at"])
    return cast(Job, job)


def execute(job: BackupJob | RestoreJob) -> None:
    try:
        if isinstance(job, BackupJob):
            job.sha256, job.file_size, job.fingerprint = make_archive(archive_path(job))
            job.source_database = settings.DATABASES["default"]["NAME"]
        else:
            backup = job.backup
            job.target_database = f"exotic_recovery_{job.pk.hex[:24]}_{job.attempts}"
            job.verification = recover_archive(
                archive_path(backup), job.target_database, backup.sha256, backup.fingerprint
            )
        job.status = JobStatus.SUCCEEDED
    except RecoveryError as exc:
        job.status = JobStatus.FAILED
        job.error = str(exc)[:255]
    except Exception:
        job.status = JobStatus.FAILED
        job.error = "La operación de recuperación no pudo completarse."
    with transaction.atomic():
        job.finished_at = timezone.now()
        job.save()
        audit_job(job, job.status, job.attempts + 1)


def process_one() -> bool:
    """One database-wide worker lock also allows recovery of interrupted running jobs."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [WORKER_LOCK])
        if not cursor.fetchone()[0]:
            return False
    try:
        job: BackupJob | RestoreJob | None = claim(BackupJob)
        if job is None:
            job = claim(RestoreJob)
        if job is None:
            return False
        execute(job)
        return True
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [WORKER_LOCK])
