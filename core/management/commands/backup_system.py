import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = (
        'Создаёт ZIP-архив с резервной копией базы данных и загруженных '
        'медиафайлов. Для SQLite используется безопасный backup API.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--output',
            default=str(settings.BASE_DIR / 'backups'),
            help='Каталог для архивов (по умолчанию <project>/backups).',
        )
        parser.add_argument(
            '--keep',
            type=int,
            default=7,
            help='Сколько последних архивов хранить (0 — не удалять старые).',
        )
        parser.add_argument(
            '--no-media',
            action='store_true',
            help='Не включать каталог MEDIA_ROOT в архив.',
        )

    def handle(self, *args, **options):
        output_dir = Path(options['output']).expanduser().resolve()
        keep = max(0, options['keep'])
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CommandError(f'Не удалось создать каталог резервных копий: {exc}')

        timestamp = timezone.localtime().strftime('%Y%m%d_%H%M%S_%f')
        archive_path = output_dir / f'ncis_kve_backup_{timestamp}.zip'
        media_root = Path(settings.MEDIA_ROOT).resolve()
        include_media = not options['no_media']

        with tempfile.TemporaryDirectory(prefix='ncis-kve-backup-') as tmp:
            tmp_dir = Path(tmp)
            database_entry = self._dump_database(tmp_dir)
            manifest = {
                'created_at': timezone.now().isoformat(),
                'database_vendor': connection.vendor,
                'database_entry': database_entry.name,
                'media_included': include_media,
                'media_root': str(media_root) if include_media else '',
            }
            with zipfile.ZipFile(
                archive_path, 'w', compression=zipfile.ZIP_DEFLATED
            ) as archive:
                archive.write(database_entry, database_entry.name)
                media_files = 0
                if include_media and media_root.exists():
                    for path in media_root.rglob('*'):
                        if not path.is_file():
                            continue
                        try:
                            path.resolve().relative_to(output_dir)
                        except ValueError:
                            pass
                        else:
                            # Не включаем сами архивы, если output внутри media.
                            continue
                        archive.write(
                            path,
                            Path('media') / path.relative_to(media_root),
                        )
                        media_files += 1
                manifest['media_files'] = media_files
                archive.writestr(
                    'manifest.json',
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                )

        removed = self._prune(output_dir, keep)
        size_mb = archive_path.stat().st_size / (1024 * 1024)
        self.stdout.write(self.style.SUCCESS(
            f'Резервная копия создана: {archive_path} ({size_mb:.2f} МБ)'
        ))
        if removed:
            self.stdout.write(
                f'Удалено старых архивов по лимиту --keep={keep}: {removed}'
            )

    def _dump_database(self, tmp_dir):
        if connection.vendor == 'sqlite':
            connection.ensure_connection()
            destination = tmp_dir / 'db.sqlite3'
            with sqlite3.connect(destination) as target:
                connection.connection.backup(target)
            return destination
        destination = tmp_dir / 'database.json'
        call_command(
            'dumpdata',
            '--natural-foreign',
            '--natural-primary',
            '-o',
            str(destination),
            verbosity=0,
        )
        return destination

    def _prune(self, output_dir, keep):
        if keep <= 0:
            return 0
        archives = sorted(output_dir.glob('ncis_kve_backup_*.zip'))
        stale = archives[:-keep] if len(archives) > keep else []
        removed = 0
        for path in stale:
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        return removed
