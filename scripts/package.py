"""Build the installable source package with no runtime state or recursive archives."""
from pathlib import Path
import gzip
import tarfile
import sys

root = Path(__file__).resolve().parents[1]
output = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "dist/server-manager.tar.gz"
output.parent.mkdir(parents=True, exist_ok=True)
extensions = {".js", ".css", ".html", ".json", ".svg", ".py", ".sh", ".md", ".tmpl", ".timer",
              ".service", ".example", ".yaml", ".mjs"}
def public_source(info):
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mode = 0o755 if info.name.endswith(".sh") else 0o644
    return info


with (output.open("wb") as target,
      gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as compressed,
      tarfile.open(fileobj=compressed, mode="w") as archive):
    for folder in ["cockpit", "backend", "stacks", "templates", "docs", "scripts", "tests", "."]:
        files = root.glob("*.md") if folder == "." else (root / folder).rglob("*")
        for path in sorted(files):
            if any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(root).parts):
                continue
            if path.is_file() and not path.is_symlink() and path.suffix in extensions and not path.name.startswith("."):
                archive.add(path, "plugin/" + str(path.relative_to(root)), recursive=False, filter=public_source)
print(output)
