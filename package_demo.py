"""Package an explicit allowlist into a downloadable, data-free demo release."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).parent
FILES = [
    "README.md",
    "requirements.txt",
    "run.sh",
    "collector.py",
    "package_demo.py",
    "evaluate.py",
    ".gitignore",
    "app/__init__.py",
    "app/analysis.py",
    "app/browse.py",
    "tools/benchmark_browse.py",
    "tests/test_browse.py",
    "docs/performance.md",
    "docs/SemanticHub-Agent-Team.md",
    "docs/verification/browse.json",
    "app/binding.py",
    "app/extract.py",
    "app/importers.py",
    "app/main.py",
    "app/model.py",
    "app/seed.py",
    "app/store.py",
    "tests/test_hub.py",
    "tests/browser.py",
    "examples/attribution.json",
    "examples/context.json",
    "examples/finereport.xml",
    "examples/finereport.cpt",
    "examples/finebi.json",
    "examples/smartbi-topic.json",
    "examples/sql-history.csv",
    "examples/service.py",
    "examples/smartbi.json",
    "examples/snapshot.json",
    "examples/questions.json",
    "ui/index.html",
    "ui/package.json",
    "ui/package-lock.json",
    "ui/tsconfig.json",
    "ui/vite.config.ts",
    "ui/public/mark.svg",
    "ui/src/base.tsx",
    "ui/src/govern.tsx",
    "ui/src/graph.tsx",
    "ui/src/intelligence.tsx",
    "ui/src/main.tsx",
    "ui/src/styles.css",
    "ui/dist/index.html",
    "ui/dist/mark.svg",
]

if __name__ == "__main__":
    target = ROOT / "runtime" / "SemanticHub.zip"
    target.parent.mkdir(exist_ok=True)
    with ZipFile(target.with_suffix(".tmp"), "w", compression=ZIP_DEFLATED) as z:
        for path in [ROOT / name for name in FILES] + [
            p
            for p in (ROOT / "ui/dist/assets").iterdir()
            if p.suffix in (".js", ".css")
        ]:
            z.write(path, "SemanticHub/" + str(path.relative_to(ROOT)))
    target.with_suffix(".tmp").replace(target)
    with ZipFile(target) as z:
        assert z.testzip() is None
        print(target, len(z.filelist), "files")
