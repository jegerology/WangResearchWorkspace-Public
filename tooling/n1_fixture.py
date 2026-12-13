"""Test-only adapted N-1 staging. Search text and decorative geometry were replaced. Never launch from its original checkout.
The pins identify the adapted compatibility fixture, NOT distribution approval.
"""
import hashlib
import os
from pathlib import Path
from tooling.windows_member import ordinary_stat, MemberIndex

N1_FILES = {
    "app.py": "566286b9a563bfc0c5e574ffd942454a61e6c7e01276b11abcb5e1f0fb91d6cf",
    "assets/app.js": "a2063992c31bf867c05f8bbd15e4172cd333a5b69f31598d38798ddda2a71ca7",
    "assets/index.html": "6802f6be7599df4f47103cebdc50f70dcb15314025493a5944d927cbfbb4df10",
    "assets/literature.css": "8eaefa2e1115afd17cfb2ca77fd6f0f185ebcf18405c913bc1a0b8804ddbb051",
    "assets/literature.html": "73cce48bf49d3fd82419565f5ffb8170ead42eb49cee19e9c5379df254fa689c",
    "assets/literature.js": "c9a5ce0478c20bae67358ee07acdd3a240439992e814ee885d294af404bc7db5",
    "assets/recovery.css": "31c8b0976b41a5cb713f151eef58b2986ad53c039fbd296c3ec2d1faf60fdede",
    "assets/recovery.html": "7f34f05113d0aa947ba0bf292b82b57b32324f5100623b0c5601f7f080527ff6",
    "assets/recovery.js": "ef8a2224e1e55b53443eea1073b0da3794c2e9625d89ee3ca1bda49c4e9cd990",
    "assets/style.css": "fba9c5b5d049bc4f4cdcfc9e5b4314aed93514af702151dae3ed470d8f2d2f4e",
    "wj_core.py": "c2581e5df118b8f91fc46775feb660c0793168f98839966b8314d219171c0b27",
    "wj_daily.py": "66370afdb08aa8ecd17ec5d3454a1fcd39fc0344a56472405f852e0abf418195",
    "wj_lit_ai.py": "037ca334a594f2fdf0cfa087d0c355c625c906997e4092fa14b98037c8e1463e",
    "wj_literature.py": "582c35364ce8893192c57befe99af40ba3c60b2f7d1027568f187fd57c83000a",
    "wj_math.py": "1e20796d35f60903d42648b683ec9172ba98e76d7980a081456319d408279652",
    "wj_projects.py": "9c533cc50d44559b268996ad1905e212b37c86ec8592edaf7ee4ef5c81804954",
    "wj_quant.py": "2beb5c5d3133184cceb5376fa2991901107aa004a2b988a9a64d42c79f79fde1",
    "wj_recovery.py": "4888228fccd73f12d8bc385370e8e28b584666b971e5c5b2e1fd04c5f33acdeb",
    "wj_research_refs.py": "4f7b36ee0147416f0d75ec8ccef1aa37785d32ab162d9a9cc0f5365d4ba899b7",
    "wj_sop_calc.py": "6534fd4cc7c2ee0eeef7fe5d1c3f18b2504cc3246a84e99681c69ac2a00b8e66",
}


def no_seed(directory):
    if any(p.name.casefold() == "library" for p in directory.iterdir()):
        raise ValueError("Adjacent Library forbidden in compatibility tests")


def stage_previous(source, destination, pins=N1_FILES):
    source, destination = Path(source), Path(destination)
    no_seed(source)
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("Fresh isolated program directory required")
    index = MemberIndex()
    verified = {}
    for name, expected in pins.items():
        index.add(name)
        path = source / name
        for parent in (path.parent, *path.parents):
            if not ordinary_stat(parent.lstat()):
                raise ValueError("Unsafe compatibility source parent")
        if not ordinary_stat(path.lstat()) or not path.is_file():
            raise ValueError("Unsafe compatibility fixture file")
        raw = path.read_bytes()
        # Git on Windows may materialize CRLF; only the exact pinned LF
        # bytes may be staged. Never accept a changed source file.
        if hashlib.sha256(raw).hexdigest() != expected:
            raw = raw.replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Compatibility fixture byte mismatch")
        verified[name] = raw
    destination.mkdir()
    for name, raw in verified.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(raw)
    no_seed(destination)


def isolated_env(area):
    # Preserve OS prerequisites, not arbitrary user settings, tokens,
    # Python import overrides, proxies, or user-specific application paths.
    keys = {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC",
            "PATHEXT", "LANG", "LC_ALL", "LC_CTYPE"}
    env = {k:v for k,v in os.environ.items() if k.upper() in keys}
    home = area / "home"
    config = area / "external config"
    temp = area / "child temp"
    for p in (home, config, temp):
        p.mkdir(exist_ok=True)
    env.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(config),
               APPDATA=str(config), XDG_CONFIG_HOME=str(config),
               XDG_DATA_HOME=str(home), XDG_CACHE_HOME=str(home),
               TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
               PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1")
    return env
