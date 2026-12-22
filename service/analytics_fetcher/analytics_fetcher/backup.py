"""Backup system for the analytics fetcher service."""

import asyncio
import logging
import os
from datetime import datetime, timedelta
from typing import Any, List

import aioboto3
import aiofiles

from .settings import AnalyticsSettings

logger = logging.getLogger(__name__)


class BackupManager:
    """Manage backups of database and cache data."""

    def __init__(self, settings: AnalyticsSettings):
        self.settings = settings
        self.backup_path = "data/backups"
        self.s3_client: Any = None
        self._s3_context: Any = None
        self.is_active = False

        # Ensure backup directory exists
        os.makedirs(self.backup_path, exist_ok=True)

    async def initialize(self) -> bool:
        """Initialize backup manager."""
        try:
            session = aioboto3.Session()
            self._s3_context = session.client(
                "s3",
                aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
                aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
                region_name=os.getenv("AWS_REGION", "us-west-2"),
            )
            self.s3_client = await self._s3_context.__aenter__()
            self.is_active = True
            return True
        except Exception as e:
            logger.error(f"Failed to initialize backup manager: {e}")
            return False

    async def start_backup_schedule(self):
        """Start scheduled backups."""
        while self.is_active:
            try:
                await self.perform_backup()
            except Exception as e:
                logger.error(f"Backup failed: {e}")

            # Wait for next backup interval
            await asyncio.sleep(self.settings.backup_interval_hours * 3600)

    async def stop(self):
        """Stop backup manager."""
        self.is_active = False
        if self.s3_client:
            await self._s3_context.__aexit__(None, None, None)

    async def perform_backup(self):
        """Perform a complete backup."""
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")

        try:
            # Database backup
            db_backup_file = f"{self.backup_path}/db_backup_{timestamp}.sql"
            await self._backup_database(db_backup_file)

            # Redis backup
            redis_backup_file = (
                f"{self.backup_path}/redis_backup_{timestamp}.rdb"
            )
            await self._backup_redis(redis_backup_file)

            # Upload to S3
            if self.settings.backup_s3_enabled:
                await self._upload_to_s3(db_backup_file)
                await self._upload_to_s3(redis_backup_file)

            # Cleanup old backups
            await self._cleanup_old_backups()

            logger.info(f"Backup completed successfully: {timestamp}")
            return True

        except Exception as e:
            logger.error(f"Backup failed: {e}")
            return False

    async def restore_from_backup(self, backup_date: str) -> bool:
        """Restore from a specific backup."""
        try:
            # Download from S3 if needed
            if self.settings.backup_s3_enabled:
                db_backup = f"db_backup_{backup_date}.sql"
                redis_backup = f"redis_backup_{backup_date}.rdb"

                await self._download_from_s3(db_backup)
                await self._download_from_s3(redis_backup)

            # Restore database
            await self._restore_database(
                f"{self.backup_path}/db_backup_{backup_date}.sql"
            )

            # Restore Redis
            await self._restore_redis(
                f"{self.backup_path}/redis_backup_{backup_date}.rdb"
            )

            logger.info(f"Restore completed successfully: {backup_date}")
            return True

        except Exception as e:
            logger.error(f"Restore failed: {e}")
            return False

    async def list_backups(self) -> List[dict]:
        """List available backups."""
        try:
            backups = []

            # List local backups
            for file in os.listdir(self.backup_path):
                if file.startswith(("db_backup_", "redis_backup_")):
                    stat = os.stat(os.path.join(self.backup_path, file))
                    backups.append(
                        {
                            "filename": file,
                            "size": stat.st_size,
                            "created_at": datetime.fromtimestamp(
                                stat.st_ctime
                            ).isoformat(),
                            "location": "local",
                        }
                    )

            # List S3 backups if enabled
            if self.settings.backup_s3_enabled:
                response = await self.s3_client.list_objects_v2(
                    Bucket=self.settings.backup_s3_bucket, Prefix="backups/"
                )

                for obj in response.get("Contents", []):
                    backups.append(
                        {
                            "filename": os.path.basename(obj["Key"]),
                            "size": obj["Size"],
                            "created_at": obj["LastModified"].isoformat(),
                            "location": "s3",
                        }
                    )

            return sorted(backups, key=lambda x: x["created_at"], reverse=True)

        except Exception as e:
            logger.error(f"Failed to list backups: {e}")
            return []

    def _db_password(self) -> str:
        """Get the database password, or fail if it is not configured."""
        if not self.settings.db_password:
            raise ValueError("Database password not configured")
        return self.settings.db_password.get_secret_value()

    async def _backup_database(self, filename: str):
        """Backup PostgreSQL database."""
        try:
            cmd = (
                f"pg_dump "
                f"-h {self.settings.db_host} "
                f"-U {self.settings.db_user} "
                f"-d {self.settings.db_name} "
                f"-f {filename}"
            )

            if self.settings.backup_encryption_enabled:
                cmd += " | gpg --encrypt -r backup@example.com"

            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={"PGPASSWORD": self._db_password()},
            )

            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                raise Exception(f"Database backup failed: {stderr.decode()}")

        except Exception as e:
            logger.error(f"Database backup failed: {e}")
            raise

    async def _backup_redis(self, filename: str):
        """Backup Redis data."""
        try:
            # Trigger Redis backup
            redis_cmd = (
                f"redis-cli "
                f"-h {self.settings.redis_host} "
                f"-p {self.settings.redis_port} "
                f"--rdb {filename}"
            )

            if self.settings.redis_password:
                redis_cmd += (
                    f" -a {self.settings.redis_password.get_secret_value()}"
                )

            if self.settings.backup_encryption_enabled:
                redis_cmd += " | gpg --encrypt -r backup@example.com"

            proc = await asyncio.create_subprocess_shell(
                redis_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                raise Exception(f"Redis backup failed: {stderr.decode()}")

        except Exception as e:
            logger.error(f"Redis backup failed: {e}")
            raise

    async def _restore_database(self, filename: str):
        """Restore PostgreSQL database."""
        try:
            cmd = (
                f"psql "
                f"-h {self.settings.db_host} "
                f"-U {self.settings.db_user} "
                f"-d {self.settings.db_name} "
                f"-f {filename}"
            )

            if self.settings.backup_encryption_enabled:
                cmd = f"gpg --decrypt {filename} | " + cmd

            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={"PGPASSWORD": self._db_password()},
            )

            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                raise Exception(f"Database restore failed: {stderr.decode()}")

        except Exception as e:
            logger.error(f"Database restore failed: {e}")
            raise

    async def _restore_redis(self, filename: str):
        """Restore Redis data."""
        try:
            # Stop Redis server
            stop_cmd = "redis-cli shutdown"

            # Copy backup file to Redis directory
            copy_cmd = f"cp {filename} /var/lib/redis/dump.rdb"

            # Start Redis server
            start_cmd = "redis-server"

            if self.settings.backup_encryption_enabled:
                copy_cmd = (
                    f"gpg --decrypt {filename} > /var/lib/redis/dump.rdb"
                )

            for cmd in [stop_cmd, copy_cmd, start_cmd]:
                proc = await asyncio.create_subprocess_shell(
                    cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )

                stdout, stderr = await proc.communicate()

                if proc.returncode != 0:
                    raise Exception(
                        f"Redis restore command failed: {stderr.decode()}"
                    )

        except Exception as e:
            logger.error(f"Redis restore failed: {e}")
            raise

    async def _upload_to_s3(self, filename: str):
        """Upload backup to S3."""
        try:
            file_key = f"backups/{os.path.basename(filename)}"

            async with aiofiles.open(filename, "rb") as f:
                await self.s3_client.upload_fileobj(
                    f, self.settings.backup_s3_bucket, file_key
                )

            logger.info(f"Uploaded backup to S3: {file_key}")

        except Exception as e:
            logger.error(f"S3 upload failed: {e}")
            raise

    async def _download_from_s3(self, filename: str):
        """Download backup from S3."""
        try:
            file_key = f"backups/{filename}"
            local_path = os.path.join(self.backup_path, filename)

            async with aiofiles.open(local_path, "wb") as f:
                await self.s3_client.download_fileobj(
                    self.settings.backup_s3_bucket, file_key, f
                )

            logger.info(f"Downloaded backup from S3: {file_key}")

        except Exception as e:
            logger.error(f"S3 download failed: {e}")
            raise

    async def _cleanup_old_backups(self):
        """Clean up old backups based on retention policy."""
        try:
            retention_days = self.settings.backup_retention_days
            cutoff_date = datetime.utcnow() - timedelta(days=retention_days)

            # Clean local backups
            for file in os.listdir(self.backup_path):
                if file.startswith(("db_backup_", "redis_backup_")):
                    file_path = os.path.join(self.backup_path, file)
                    stat = os.stat(file_path)

                    if datetime.fromtimestamp(stat.st_ctime) < cutoff_date:
                        os.remove(file_path)
                        logger.info(f"Deleted old backup: {file}")

            # Clean S3 backups
            if self.settings.backup_s3_enabled:
                response = await self.s3_client.list_objects_v2(
                    Bucket=self.settings.backup_s3_bucket, Prefix="backups/"
                )

                for obj in response.get("Contents", []):
                    if obj["LastModified"] < cutoff_date:
                        await self.s3_client.delete_object(
                            Bucket=self.settings.backup_s3_bucket,
                            Key=obj["Key"],
                        )
                        logger.info(f"Deleted old S3 backup: {obj['Key']}")

        except Exception as e:
            logger.error(f"Cleanup failed: {e}")
            raise
