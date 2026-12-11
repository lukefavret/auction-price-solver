"""Store opt-in captures and bundle them for sharing."""
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZIP_DEFLATED, ZipFile


class CaptureArchive:
    def __init__(self, root):
        self.root = root
        self.folder = None
        self.count = 0

    def save(self, lines, png):
        if self.folder is None:
            self.root.mkdir(parents=True, exist_ok=True)
            prefix = datetime.now().strftime('capture-%Y%m%d-%H%M%S-')
            self.folder = Path(mkdtemp(prefix=prefix, dir=self.root))
        self.count += 1
        path = self.folder / f'{self.count:03d}.txt'
        if png is not None:
            path.with_suffix('.png').write_bytes(png)
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return path

    def save_receipt_image(self, auction_id, kind, png):
        folder = self.root / 'gameplay' / 'receipts'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'{auction_id}-{kind}.png'
        path.write_bytes(png)
        return f'receipts/{path.name}'

    def export(self, part_limit=28 * 1024 * 1024):
        if self.folder is None:
            return []
        groups = []
        part = []
        size = 0
        for log in sorted(self.folder.glob('*.txt')):
            image = log.with_suffix('.png')
            files = [log, image] if image.is_file() else [log]
            total = sum(path.stat().st_size for path in files)
            if part and size + total > part_limit:
                groups.append(part)
                part = []
                size = 0
            part.extend(files)
            size += total
        if part:
            groups.append(part)
        paths = []
        for i, files in enumerate(groups, 1):
            suffix = f'-part{i:02d}' if len(groups) > 1 else ''
            path = self.root / f'{self.folder.name}{suffix}.zip'
            with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
                for file in files:
                    archive.write(file, arcname=file.name)
            paths.append(path)
        return paths
