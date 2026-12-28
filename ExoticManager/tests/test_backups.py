import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.backups.database import RecoveryError, assert_recovery_database
from apps.backups.models import BackupJob, JobStatus, RestoreJob
from apps.backups.services import claim, process_one
from apps.businesses.services import create_business
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_platform_backup_and_isolated_restoration(settings, tmp_path):
    settings.BACKUP_ROOT = tmp_path
    operator=User.objects.create_superuser('recovery_operator',password='test-only-operator-password')
    owner=User.objects.create_user('recovery_owner',password='test-only-owner-password')
    business=create_business(actor=owner,name='Recovery')
    another=create_business(actor=owner,name='Another')
    client=APIClient()
    prefix=f'/api/v1/businesses/{business.pk}/'
    client.force_login(owner)
    assert 'backups' not in {row['code'] for row in client.get(prefix+'modules/').json()}
    assert client.get(prefix+'backups/').status_code==404
    assert client.post(prefix+'backups/',{},format='json').status_code==404
    client.force_login(operator)
    assert 'backups' in {row['code'] for row in client.get(prefix+'modules/').json()}
    assert client.post(prefix+'backups/',{'target_database':'live'},format='json').status_code==400
    response=client.post(prefix+'backups/',{},format='json')
    assert response.status_code==202, response.json()
    job_id=response.json()['id']
    assert client.post(prefix+f'backups/{job_id}/restore/',{},format='json').status_code==400
    assert client.get(prefix+f'backups/{job_id}/download/').status_code==404
    # A crashed worker has already claimed the job; another worker can recover it.
    assert claim(BackupJob).attempts==1
    content=b'controlled-archive'
    checksum=hashlib.sha256(content).hexdigest()
    fingerprint={'ledger_posting':{'rows':0,'sha256':hashlib.sha256(b'').hexdigest()}}
    def make(path:Path):
        path.write_bytes(content)
        return checksum,len(content),fingerprint
    with patch('apps.backups.services.make_archive',side_effect=make):
        assert process_one()
    job=BackupJob.objects.get(pk=job_id)
    assert job.status==JobStatus.SUCCEEDED and job.attempts==2
    response=client.get(prefix+f'backups/{job_id}/download/')
    assert response.status_code==200 and response['Cache-Control']=='private, no-store'
    assert b''.join(response.streaming_content)==content
    assert client.get(f'/api/v1/businesses/{another.pk}/backups/{job_id}/').status_code==404
    with pytest.raises(IntegrityError), transaction.atomic():
        RestoreJob.objects.create(business=another,backup=job,requested_by=operator)
    restore=client.post(prefix+f'backups/{job_id}/restore/',{},format='json')
    assert restore.status_code==202,restore.json()
    restore_id=restore.json()['id']
    with patch('apps.backups.services.recover_archive',return_value={'fingerprints_match':True,'table_count':1}) as recover:
        assert process_one()
        assert recover.call_args.args[1].startswith('exotic_recovery_')
        assert recover.call_args.args[2:]==(checksum,fingerprint)
    assert client.get(prefix+f'restore_jobs/{restore_id}/').json()['status']=='succeeded'
    (tmp_path/f'{job_id}.dump').write_bytes(b'corrupted-archive!')
    assert client.get(prefix+f'backups/{job_id}/download/').status_code==404
    failed=client.post(prefix+'backups/',{},format='json').json()['id']
    with patch('apps.backups.services.make_archive',side_effect=RecoveryError('Falló la copia.')):
        assert process_one()
    assert BackupJob.objects.get(pk=failed).status=='failed'
    assert not process_one()
    with pytest.raises(RecoveryError):
        assert_recovery_database(settings.DATABASES['default']['NAME'])
