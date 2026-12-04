"""Упаковка: то, что ломается молча и всплывает только у пользователя."""
import re
import sys
from importlib import resources
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # 3.10: tomllib -- стандартная библиотека только с 3.11
    import tomli as tomllib

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_tiktoken_cache_ships_with_the_package():
    # Если кэш не попал в пакет, счёт токенов уходит в сеть: в офлайне это отказ,
    # и заметит его пользователь, а не мы.
    cache = resources.files("trimitdown") / "tiktoken_cache"
    assert cache.is_dir()
    assert (cache / "9b5ad71b2ce5302211f9c61530b329a4922fc6a4").is_file()

    package_data = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )["tool"]["setuptools"]["package-data"]
    # Проверяем декларацию, а не только editable src/: без неё wheel теряет кэш,
    # хотя проверка resources.files() на машине разработчика остаётся зелёной.
    assert "tiktoken_cache/*" in package_data["trimitdown"]


def test_office_extra_carries_no_audio_or_model_stack():
    # pip/uvx is the channel for documents and is valued for being light. The
    # extra is anydoc and markdownify; nothing in it may bring a model runtime
    # or an audio stack with it, which was the cost of the markitdown era
    # (magika, onnxruntime, pydub). Naming markitdown, or any of those, in the
    # extra again must fail this test. olefile is the one addition since: pure
    # Python, BSD, and the only way trimitdown.office_inspect can look inside a
    # DOC; adding anything else to the extra means changing this line on purpose.
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names = {Requirement(r).name for r in project["project"]["optional-dependencies"]["office"]}

    assert names == {"firecrawl-anydoc", "markdownify", "olefile"}


def test_library_dependencies_are_not_exact_pins():
    """Changing one library dependency to ``name==version`` must fail this test.

    The published library deliberately leaves dependency selection to its
    consumer. This examines its declared metadata, not the currently installed
    environment, because an artifact lock must not turn into a library pin.

    The engine that determines the output is exempt, and the exemption is
    narrow on purpose. Its exact pin is a decision about output quality: a
    range would raise the engine silently on a rebuild, and the engine is what
    the output is made of, so raising it is meant to be its own commit.

    Until 0.2 that engine was our own trimitdown-pdf, which nobody else
    publishes, so its pin could not collide with anyone's graph. Since 0.2 it
    is pdf-inspector, and the same argument holds with more force: the route
    keys on its reason identifiers ("scanned", "invisible_text_layer",
    "suspected_garbled_text"), which upstream does not document, and between
    0.2.6 and 1.25.2 a new way of silently emptying a page appeared. The cost
    -- a consumer pinning another pdf-inspector cannot install us -- is
    accepted; the weekly pdf-inspector-latest canary is what keeps the pin
    from going stale. Every other dependency stays a range.
    """
    from packaging.requirements import Requirement

    output_engines = {"pdf-inspector", "pdf_inspector"}
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    exact_pins = []
    for declared in project["project"]["dependencies"]:
        requirement = Requirement(declared)
        if requirement.name in output_engines:
            continue
        if any(
            specifier.operator in {"==", "==="}
            and not specifier.version.endswith(".*")
            for specifier in requirement.specifier
        ):
            exact_pins.append(declared)

    assert not exact_pins, (
        "library dependencies must remain ranges; exact pins belong in "
        f"requirements.lock: {exact_pins}"
    )


def test_the_output_engine_is_pinned_exactly():
    """The other half of the exemption above: the engine must actually be pinned.

    Relaxing pdf-inspector to a range passes the test above (ranges are always
    allowed) and lets a rebuild pick up a renamed reason identifier, after which
    the route stops catching scans without a word. This is what fails then.

    The installed version is deliberately not compared: the weekly canary runs
    this suite against the newest pdf-inspector on purpose.
    """
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    engine = next(
        Requirement(declared)
        for declared in project["project"]["dependencies"]
        if Requirement(declared).name == "pdf-inspector"
    )
    specifiers = list(engine.specifier)
    assert len(specifiers) == 1 and specifiers[0].operator == "==", (
        f"pdf-inspector must be pinned exactly, found {engine}"
    )


def test_declared_version_is_the_one_that_ships():
    from trimitdown import __version__

    assert __version__ == "0.3.2"


def test_version_has_exactly_one_source():
    # Раньше версия жила в двух местах и они были обязаны совпадать, ничем к
    # этому не принуждаясь. Второй источник удалён; тест не даёт ему вернуться.
    assert not (REPO_ROOT / "core" / "version.py").exists()

    sources = list((REPO_ROOT / "src").rglob("*.py")) + [
        REPO_ROOT / "server_app.py",
        REPO_ROOT / "docker-server" / "app.py",
        REPO_ROOT / "pyproject.toml",
        *REPO_ROOT.glob(".github/ISSUE_TEMPLATE/*.yml"),
        *REPO_ROOT.glob(".github/workflows/*.yml"),
    ]
    from trimitdown import __version__

    version_literals = []
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(
            r"(?<![\d.])" + re.escape(__version__) + r"(?!\d)", text
        ):
            before = text[: match.start()].rsplit("\n", 1)[-1]
            # Литерал в спецификаторе зависимости -- ограничение на чужой пакет, а
            # не второй источник нашей версии, и отличается он контекстом: перед
            # версией зависимости всегда стоит оператор сравнения. Первая версия
            # этой проверки исключала одну конкретную строку с пином движка по
            # шаблону и поэтому сработала на version pin pdfplumber в workflow --
            # правило должно быть общим, иначе каждый новый пин ломает тест.
            if re.search(r"[<>=!~]=?\s*$", before):
                continue
            version_literals.append(
                f"{path.relative_to(REPO_ROOT).as_posix()}:{match.group()}"
            )
    assert version_literals == ["src/trimitdown/__init__.py:" + __version__], (
        f"номер версии продублирован литералом в {version_literals}"
    )


def test_changelog_has_a_section_for_the_declared_version():
    """Notes with no description of the changes are notes we have already shipped.

    The pipeline builds release notes from a template that has no place for one,
    so the description was typed in by hand -- twice -- and lost once when the
    draft was recreated. The section in CHANGELOG.md is what the notes are built
    from: a missing section has to stop the build rather than quietly produce
    notes that say nothing.

    Uses the parser the pipeline itself calls rather than a second regex of its
    own: two readers of one file drift apart, and then the suite is green about
    a section the release job cannot find.
    """
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from changelog_section import section

    from trimitdown import __version__

    body = section((REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)
    assert body, f"CHANGELOG.md has no section describing {__version__}"


def test_api_mode_reports_the_package_version():
    # То, что видит пользователь в UI, обязано быть тем же числом, что публикуется
    # на PyPI, -- в этом весь смысл унификации.
    sys.path.insert(0, str(REPO_ROOT))
    from server_app import VERSION
    from trimitdown import __version__

    assert VERSION == __version__ == "0.3.2"


def test_specs_reference_the_package_cache_path():
    # datas указывали на core/tiktoken_cache, которого больше нет. PyInstaller не
    # падает на отсутствующем datas-пути -- он просто соберёт бандл без кэша.
    for spec in ("main.spec", "windows.spec"):
        text = "\n".join(
            line
            for line in (REPO_ROOT / spec).read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        assert (
            "('src/trimitdown/tiktoken_cache', 'trimitdown/tiktoken_cache')" in text
        ), f"{spec} lost the package cache datas entry"
        assert re.search(r"pathex\s*=\s*\[[^\]]*['\"]src['\"]", text), (
            f"{spec} no longer puts src on PyInstaller's import path"
        )
        # Same silent-omission failure mode as the cache path above, but for the
        # web UI: PyInstaller does not fail the build when a datas source is
        # missing or was simply never listed -- it just ships a bundle without
        # it. Drop ('static', 'static') and the app builds clean, then dies at
        # startup mounting StaticFiles("static"), a failure only a user sees.
        assert "('static', 'static')" in text, (
            f"{spec} lost the static/ datas entry -- the packaged app has no UI"
        )


def test_compose_bind_mount_sources_exist_in_a_fresh_clone():
    # Образ собирается зелёным, а контейнер не стартует: docker-compose требует,
    # чтобы источник bind mount существовал. Git пустых каталогов не хранит,
    # поэтому свежий клон падал на `archive does not exist` -- поймано на NAS
    # при переустановке, а не тестом.
    compose = (REPO_ROOT / "docker-server" / "docker-compose.yaml").read_text(
        encoding="utf-8"
    )
    sources = re.findall(r"^\s*-\s+(\./[^:]+):", compose, flags=re.MULTILINE)

    assert sources, "в compose не нашлось ни одного bind mount -- проверка ослепла"
    for source in sources:
        path = (REPO_ROOT / "docker-server" / source).resolve()
        assert path.is_dir(), f"{source} нет в репозитории: контейнер не запустится"


def _distribution_key(requirement: str) -> str:
    name = re.split(r"[<>=!~\[]", requirement, maxsplit=1)[0]
    return re.sub(r"[._-]+", "-", name).lower()


def test_docker_installs_the_hashed_lock_before_local_projects():
    """Removing the lock install or ``--no-deps`` must make this test fail.

    The direct runtime requirements must also be present in the lock. The
    release workflow running on each target platform is the proof that the
    universal lock installs there.
    """
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime_dependencies = {
        _distribution_key(requirement)
        for requirement in [
            *project["project"]["dependencies"],
            *project["project"]["optional-dependencies"]["server"],
            # Not the "office" extra, since 0.3.0: the image's requirements.lock
            # still locks markitdown, not firecrawl-anydoc, and the server is
            # closed (owner's decision) so its office path is accepted broken.
            # Putting the extra back here without regenerating that lock fails
            # this test on purpose -- that is the moment to reopen the server.
        ]
    }
    engine = _distribution_key("trimitdown-pdf")
    dockerfile = (REPO_ROOT / "docker-server" / "Dockerfile").read_text(encoding="utf-8")
    instructions = [
        line.strip()
        for line in dockerfile.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    lock = (REPO_ROOT / "requirements.lock").read_text(encoding="utf-8")
    locked_packages = {
        _distribution_key(line)
        for line in lock.splitlines()
        if re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*==", line)
    }

    assert "COPY requirements.lock ./" in instructions
    assert "RUN pip install --no-cache-dir --require-hashes -r requirements.lock" in instructions
    # Not editable. An editable install leaves a .pth pointing at /app/src, so
    # the image would depend on the source tree still sitting where it was
    # copied; the console entry point is the whole reason the app is installed
    # as a package here rather than copied in.
    assert "RUN pip install --no-cache-dir --no-deps . ./packages/trimitdown-pdf" in instructions
    assert runtime_dependencies - {engine} <= locked_packages


def test_the_pii_hook_offers_no_bypass():
    """The guard must not hand out the key to itself.

    The hook printed `git commit --no-verify` twice as its own advice, in the
    two places a contributor reads only when they are already blocked and in a
    hurry -- while AGENTS.md forbids the bypass in as many words. Personal data
    reached this repository in public once; the cost of that is not
    hypothetical, and a documented escape hatch is how it happens twice.

    Scanning only the hook is deliberate. A repo-wide scan for the flag would
    fail on AGENTS.md, which has to be able to name the thing it forbids -- the
    same trap as a version scanner that cannot tell a source from a mention.
    """
    hook = (REPO_ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    assert "--no-verify" not in hook, \
        "the PII hook mentions its own bypass; reword the message instead"

    # Weak on purpose, and the only part that can be: it catches the rule being
    # deleted, not the rule being restated badly.
    rules = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "--no-verify" in rules, \
        "AGENTS.md no longer forbids the bypass -- the prohibition was the point"


def test_the_bundle_cannot_silently_build_cryptography_from_source():
    """The macOS app died for its whole life on a package pip built on the fly.

    cryptography 49.0.0 dropped macOS x86_64 wheels upstream, so on the Intel
    runner pip fetched the sdist and linked it against whatever OpenSSL Homebrew
    happened to have. Two different OpenSSL builds then entered the bundle under
    one basename, PyInstaller kept the older one, and dlopen failed on a symbol
    that only the newer one defines.

    Two independent assertions, because the two failures are different: the
    range going stale, and the source build coming back. Neither is the real
    guarantee -- the smoke launch in CI is, and it goes red if this regresses.
    This one is the early warning that fires in the portable suite, seconds
    after the edit instead of minutes into a macOS build.
    """
    from packaging.requirements import Requirement
    from packaging.version import Version

    text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines()
             if line.strip() and not line.strip().startswith("#")]

    def named(line):
        # Path installs (./packages/..., -e .[server]) are not PEP 508 and are
        # not what this test is about.
        try:
            return Requirement(line)
        except Exception:
            return None

    pins = [req for req in map(named, lines)
            if req is not None and req.name == "cryptography"]
    assert pins, "cryptography is unconstrained: the bundle takes whatever resolves"
    # The property, not the text: any release without a macOS x86_64 wheel must
    # be excluded. Asserting the literal "<49" would pass on ">=49".
    assert not pins[0].specifier.contains(Version("49.0.0")), \
        "cryptography 49.0.0 publishes no macOS x86_64 wheel; the Intel bundle " \
        "would be built from source against an OpenSSL nobody chose"

    assert "--only-binary=cryptography" in lines, \
        "without --only-binary a vanished wheel becomes a silent source build " \
        "instead of a failed install"


def test_the_servers_secret_cannot_be_committed():
    """Removing the .gitignore rule must fail this test.

    `.env` holds the shared secret that stands between the archive and anyone
    who can reach the port. Untracked is not protection: `git add -A` takes
    untracked files, and a secret in a public repository cannot be un-published
    by deleting it later.

    Asks git rather than reading .gitignore for a substring: a rule can be
    present and overridden by a later one, and the file would still look right.
    """
    import subprocess

    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "docker-server/.env"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    template = subprocess.run(
        ["git", "check-ignore", "-q", "docker-server/.env.example"],
        cwd=REPO_ROOT,
        capture_output=True,
    )

    assert ignored.returncode == 0, "docker-server/.env is not ignored by git"
    assert template.returncode == 1, "the template must stay in the repository"


def test_office_formats_are_an_extra_pinned_exactly():
    """anydoc is pinned exactly, markdownify has a floor, and neither is in the base install.

    The pin is a decision about output, like pdf-inspector's: anydoc is a young
    project and what every office document turns into is behaviour that was
    measured against the pinned release. A range would let a rebuild change it silently.
    Relaxing the pin to a range, dropping markdownify's floor, or moving either
    package into the base dependencies must fail this test.
    """
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    base = {_distribution_key(r) for r in project["project"]["dependencies"]}
    assert not base & {"firecrawl-anydoc", "markdownify", "markitdown"}

    office = {
        Requirement(r).name: Requirement(r)
        for r in project["project"]["optional-dependencies"]["office"]
    }
    anydoc = list(office["firecrawl-anydoc"].specifier)
    assert len(anydoc) == 1 and anydoc[0].operator == "==", (
        f"firecrawl-anydoc must be pinned exactly, found {office['firecrawl-anydoc']}"
    )
    markdownify = office["markdownify"].specifier
    assert markdownify, "markdownify needs a lower bound"
    assert not markdownify.contains("1.1.0")  # the render API changed at 1.2
    assert markdownify.contains("1.2.3")


def test_ci_installs_what_the_office_tests_need():
    """requirements-dev.txt must carry the office extra at the same pins.

    CI installs only that file, and the suite asserts zero skips: if anydoc or
    markdownify were missing there the office tests would fail, but if the
    pins drifted they would pass against a version the package does not ship.
    Removing a line from requirements-dev.txt, or changing a pin on one side
    only, must fail this test. python-docx and openpyxl write the fixtures.
    """
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extra = {
        Requirement(r).name: Requirement(r)
        for r in project["project"]["optional-dependencies"]["office"]
    }
    dev = {}
    for line in (REPO_ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and not line.startswith("-"):
            requirement = Requirement(line)
            dev[requirement.name] = requirement

    for name, requirement in extra.items():
        assert name in dev, f"requirements-dev.txt does not install {name}"
        assert str(dev[name].specifier) == str(requirement.specifier), (
            f"{name}: dev pins {dev[name].specifier}, the extra declares {requirement.specifier}"
        )
    assert {"python-docx", "openpyxl"} <= set(dev)
def test_hashed_locks_match_exact_engine_pins():
    """The release and PyPI gates install from requirements-dev.lock with --no-deps.

    If a pin raise updates pyproject.toml and requirements-dev.txt without
    recompiling the hashed locks, CI on the PR tests the new engines while the
    irreversible release and PyPI gates silently test the old ones. Checking
    the lock files on disk (never the installed version, so the weekly canary
    keeps working) fails immediately if either pin drifts out of sync.
    """
    from packaging.requirements import Requirement

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pdf_pin = next(
        Requirement(r) for r in project["project"]["dependencies"]
        if Requirement(r).name == "pdf-inspector"
    )
    anydoc_pin = next(
        Requirement(r) for r in project["project"]["optional-dependencies"]["office"]
        if Requirement(r).name == "firecrawl-anydoc"
    )
    pdf_line = f"pdf-inspector{pdf_pin.specifier}"
    anydoc_line = f"firecrawl-anydoc{anydoc_pin.specifier}"

    def locked_specs(lock_name: str) -> set[str]:
        return {
            line.split()[0].rstrip("\\")
            for line in (REPO_ROOT / lock_name).read_text(encoding="utf-8").splitlines()
            if re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*==", line)
        }

    dev_specs = locked_specs("requirements-dev.lock")
    runtime_specs = locked_specs("requirements.lock")
    assert pdf_line in dev_specs, f"requirements-dev.lock drifted from {pdf_line}"
    assert anydoc_line in dev_specs, f"requirements-dev.lock drifted from {anydoc_line}"
    assert pdf_line in runtime_specs, f"requirements.lock drifted from {pdf_line}"
