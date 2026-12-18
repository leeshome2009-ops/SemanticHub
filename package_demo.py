"""Package an explicit allowlist into a downloadable, data-free demo release."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).parent
FILES = [
    "README.md",
    "requirements.txt",
    "run.sh",
    "run_query_demo.sh",
    "tests/browser_releases.py",
    "tests/test_frm.py",
    "tests/test_releases.py",
    "tools/verify_release.py",
    "docs/execution.md",
    "docs/frm.md",
    "examples/execution-sources.json",
    "semantic-runtime/pom.xml",
    "semantic-runtime/README.md",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/Compiler.java",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/DimensionAccess.java",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/ReleaseExecutor.java",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/RuntimeApi.java",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/RuntimeApp.java",
    "semantic-runtime/src/main/java/cn/semantichub/runtime/Trade.java",
    "semantic-runtime/src/main/resources/application.properties",
    "semantic-runtime/src/main/resources/data.sql",
    "semantic-runtime/src/main/resources/schema.sql",
    "semantic-runtime/src/main/resources/trade.json",
    "semantic-runtime/src/test/java/cn/semantichub/runtime/ReleaseExecutorTest.java",
    "semantic-runtime/src/test/java/cn/semantichub/runtime/RuntimeApiTest.java",
    "collector.py",
    "dimension_collector.py",
    "examples/initialization.json",
    "app/bootstrap.py",
    "app/bridge.py",
    "app/releases.py",
    "app/frm.py",
    "app/initialization.py",
    "tests/browser_initialization.py",
    "tests/test_initialization.py",
    "tools/rehearse_onboarding.py",
    "docs/enterprise-integration.md",
    "docs/design/editions/SemanticHub-Enterprise-Integration.pdf",
    "docs/design/initialization.md",
    "docs/design/screens/initialize.png",
    "ui/src/initialize.tsx",
    "ui/src/initialize.css",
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
    "examples/finereport.frm",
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
    "ui/src/FormEvidence.tsx",
    "ui/src/releases.tsx",
    "ui/src/releases.css",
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
