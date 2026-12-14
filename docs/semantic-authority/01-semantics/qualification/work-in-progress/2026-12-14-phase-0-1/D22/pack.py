import zipfile,hashlib
from pathlib import Path
files=[p for p in Path('.').iterdir() if p.suffix in ['.lean','.md','.csv','.log','.tsv','.smt2','.py','.sh'] and p.name not in {'setup.py','ag.log'}]
files+=[Path('prior.zip')]
for d in ('inputs',):files+=list(Path(d).glob('*'))
assert all(p.is_file() and not p.is_symlink() for p in files)
s=Path('SHA256SUMS')
s.write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p)+'\n' for p in sorted(files)))
z=Path('UIF-Phase-0-1-Joint.zip')
with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as out:
 for f in [s,*sorted(files)]:out.write(f)
print(len(files),z.stat().st_size,hashlib.sha256(z.read_bytes()).hexdigest())
