import importlib.metadata
from pathlib import Path

from errbot.backend_plugin_manager import BackendPluginManager
from errbot.bootstrap import CORE_BACKENDS
from errbot.core import ErrBot
from errbot.utils import entry_point_plugins, find_roots


def test_entry_point_registered():
    eps = importlib.metadata.entry_points(group="errbot.backend_plugins")
    names = [ep.name for ep in eps]
    assert "slack" in names

    ep = next(ep for ep in eps if ep.name == "slack")
    backend_cls = ep.load()
    assert backend_cls.__name__ == "SlackBackend"


def test_entry_point_discovers_plug_file():
    paths = entry_point_plugins("errbot.backend_plugins")
    plug_files = [Path(p) / "slackv3.plug" for p in paths if (Path(p) / "slackv3.plug").exists()]
    assert plug_files, "Expected slackv3.plug to be discoverable via errbot.backend_plugins entry point"


def test_repo_root_discovers_plug_file():
    repo_root = Path(__file__).resolve().parent.parent
    roots = find_roots(str(repo_root))
    expected = str(repo_root / "src" / "slackv3")
    assert expected in roots


def test_backend_plugin_manager_discovers_via_entry_point():
    bpm = BackendPluginManager(
        bot_config=None,
        base_module="errbot.backends",
        plugin_name="SlackV3",
        base_class=ErrBot,
        base_search_dir=CORE_BACKENDS,
    )
    assert bpm.plugin_info is not None
    assert bpm.plugin_info.name == "SlackV3"
    assert bpm.plugin_info.location.name == "slackv3.plug"
