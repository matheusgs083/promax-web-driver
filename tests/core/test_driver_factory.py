from __future__ import annotations

from dataclasses import dataclass

from core.browser.driver_factory import DriverFactory


@dataclass
class FakeSettings:
    edge_path: str = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    driver_path: str | None = r"C:\drivers\IEDriverServer.exe"
    require_window_focus: bool = False


def test_get_driver_configures_edge_ie_mode(monkeypatch, ie_mode_options):
    captured: dict[str, object] = {}

    def fake_ie(service, options):
        captured["service"] = service
        captured["options"] = options
        return "fake-driver"

    class FakeService:
        def __init__(self, executable_path):
            self.executable_path = executable_path

    monkeypatch.setattr("core.browser.driver_factory.get_settings", lambda: FakeSettings())
    monkeypatch.setattr("core.browser.driver_factory.os.path.exists", lambda path: path == FakeSettings().driver_path)
    monkeypatch.setattr("core.browser.driver_factory.IEService", FakeService)
    monkeypatch.setattr("core.browser.driver_factory.webdriver.Ie", fake_ie)

    driver = DriverFactory.get_driver()

    assert driver == "fake-driver"
    options = captured["options"]
    capabilities = options.to_capabilities()
    ie_capabilities = capabilities["se:ieOptions"]
    assert options.attach_to_edge_chrome is False
    assert options.require_window_focus is FakeSettings().require_window_focus
    assert options.page_load_strategy == ie_mode_options.page_load_strategy
    assert ie_capabilities["ie.edgechromium"] is True
    assert ie_capabilities["ie.edgepath"] == FakeSettings().edge_path


def test_get_driver_permite_desligar_window_focus(monkeypatch):
    captured: dict[str, object] = {}

    @dataclass
    class FocusOffSettings(FakeSettings):
        require_window_focus: bool = False

    def fake_ie(service, options):
        captured["options"] = options
        return "fake-driver"

    class FakeService:
        def __init__(self, executable_path):
            self.executable_path = executable_path

    monkeypatch.setattr("core.browser.driver_factory.get_settings", lambda: FocusOffSettings())
    monkeypatch.setattr(
        "core.browser.driver_factory.os.path.exists",
        lambda path: path == FocusOffSettings().driver_path,
    )
    monkeypatch.setattr("core.browser.driver_factory.IEService", FakeService)
    monkeypatch.setattr("core.browser.driver_factory.webdriver.Ie", fake_ie)

    driver = DriverFactory.get_driver()

    assert driver == "fake-driver"
    assert captured["options"].require_window_focus is False


def test_get_driver_reintenta_subida_do_iedriver(monkeypatch):
    chamadas_ie = {"count": 0}

    class FakeService:
        def __init__(self, executable_path):
            self.executable_path = executable_path

    def fake_ie(service, options):
        chamadas_ie["count"] += 1
        if chamadas_ie["count"] == 1:
            raise TimeoutError("startup timeout")
        return {"service": service, "options": options}

    monkeypatch.setattr("core.browser.driver_factory.get_settings", lambda: FakeSettings())
    monkeypatch.setattr("core.browser.driver_factory.os.path.exists", lambda path: path == FakeSettings().driver_path)
    monkeypatch.setattr("core.browser.driver_factory.IEService", FakeService)
    monkeypatch.setattr("core.browser.driver_factory.webdriver.Ie", fake_ie)
    monkeypatch.setattr("core.browser.driver_factory.time.sleep", lambda *_args, **_kwargs: None)

    driver = DriverFactory.get_driver()

    assert chamadas_ie["count"] == 2
    assert driver["service"].executable_path == FakeSettings().driver_path


def test_startup_failure_stops_only_its_service(monkeypatch):
    services = []

    class FakeService:
        def __init__(self, executable_path):
            self.stopped = False
            services.append(self)

        def stop(self):
            self.stopped = True

    def fake_ie(service, options):
        if len(services) == 1:
            raise TimeoutError("falha de inicialização")
        return service

    monkeypatch.setattr("core.browser.driver_factory.IEService", FakeService)
    monkeypatch.setattr("core.browser.driver_factory.webdriver.Ie", fake_ie)
    monkeypatch.setattr("core.browser.driver_factory.time.sleep", lambda *_: None)
    result = DriverFactory._iniciar_ie_driver(executable_path="driver", ie_options=None, origem="teste")
    assert len(services) == 2
    assert services[0].stopped is True
    assert result is services[1]
    assert services[1].stopped is False
